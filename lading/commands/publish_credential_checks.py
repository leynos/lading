"""Resolve one registry's credentials against Cargo's documented sources.

This module owns the per-registry decision. It resolves the provider chain
through :mod:`lading.commands.publish_cargo_providers`, reads the token-source
walk from :mod:`lading.commands.publish_credential_sources`, and returns a
frozen result that records every source examined.

The decision is conservative. A token that is present wins; an unreadable file
that might hold one makes the result indeterminate rather than missing; a
provider lading cannot run is deferred to Cargo by identifier; and ``missing``
is returned only when no token exists and no provider remains that Cargo could
try.

Examples
--------
>>> from pathlib import Path
>>> from lading.commands.publish_cargo_config import discover_cargo_configuration
>>> from lading.commands.publish_cargo_files import discover_credential_file
>>> from lading.commands.publish_credential_checks import check_registry
>>> from lading.commands.publish_credential_model import RegistrySources
>>> sources = RegistrySources(
...     registry="crates-io",
...     configuration=discover_cargo_configuration(
...         Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
...     ),
...     credentials=discover_credential_file(Path("/nonexistent/cargo-home")),
...     cargo_home=Path("/nonexistent/cargo-home"),
...     cargo_home_is_relative=False,
...     environ={"CARGO_REGISTRY_TOKEN": "example"},
... )
>>> check_registry(sources).outcome.value
'found'
"""

import collections.abc as cabc
import dataclasses as dc

from lading.commands import publish_cargo_config, publish_cargo_providers
from lading.commands import publish_credential_model as model
from lading.commands.publish_cargo_config import CARGO_PLAINTEXT_PROVIDER
from lading.commands.publish_credential_sources import (
    TokenSourceResult,
    scan_token_sources,
)

# Source kinds whose files sit inside the Cargo home or the staged tree, so a
# relative ``CARGO_HOME`` can move them between the check and ``cargo publish``.
_CARGO_HOME_SENSITIVE_KINDS = frozenset({
    model.CredentialSourceKind.CREDENTIALS_FILE,
    model.CredentialSourceKind.CONFIGURATION,
})


def check_registry(sources: model.RegistrySources) -> model.RegistryCredentialCheck:
    """Resolve the credential outcome for one registry.

    Parameters
    ----------
    sources : model.RegistrySources
        The registry name and the Cargo views consulted for it.

    Returns
    -------
    model.RegistryCredentialCheck
        The outcome, the winning or indeterminate source kind, and every
        checked source.
    """
    # The provider and the token source must be read under the same name,
    # which Cargo resolves from the target's index URL.
    credential_name = publish_cargo_providers.effective_registry_name(
        sources.registry, sources.configuration, sources.environ
    )
    chain = publish_cargo_config.resolve_provider_chain(
        credential_name, sources.configuration, sources.environ
    )
    if not chain:
        chain = ((CARGO_PLAINTEXT_PROVIDER,),)
    primary = publish_cargo_config.provider_identifier(chain[0])
    if primary != CARGO_PLAINTEXT_PROVIDER:
        return _deferred_check(sources, chain[0])
    return _check_token_provider(sources, chain[1:])


def _check_token_provider(
    sources: model.RegistrySources,
    remaining: cabc.Sequence[tuple[str, ...]],
) -> model.RegistryCredentialCheck:
    """Resolve the outcome when ``cargo:token`` has the highest precedence."""
    return _verdict(sources, scan_token_sources(sources), remaining)


def _verdict(
    sources: model.RegistrySources,
    sources_result: TokenSourceResult,
    remaining: cabc.Sequence[tuple[str, ...]],
) -> model.RegistryCredentialCheck:
    """Choose the outcome once every token source has been checked.

    Returns
    -------
    model.RegistryCredentialCheck
        The resolved result for one registry.
    """
    checked = list(sources_result.checked)
    if sources.cargo_home_is_relative and _winner_is_a_cargo_home_file(sources_result):
        return _relative_home_result(sources, checked)
    if sources_result.winner is not None:
        return _result(
            sources,
            _Verdict(
                model.CredentialCheckOutcome.FOUND, sources_result.winner, checked
            ),
        )
    fallback = _first_tokenless_fallback(remaining)
    if fallback is not None:
        checked.append(_provider_check(fallback))
        return _result(
            sources,
            _Verdict(
                model.CredentialCheckOutcome.PROVIDER_DEFERRED,
                model.CredentialSourceKind.PROVIDER,
                checked,
            ),
        )
    if sources.cargo_home_is_relative:
        return _relative_home_result(sources, checked)
    if sources_result.indeterminate is not None:
        return _result(
            sources,
            _Verdict(
                model.CredentialCheckOutcome.INDETERMINATE,
                sources_result.indeterminate,
                checked,
                failure_source=sources_result.failure,
            ),
        )
    return _result(
        sources,
        _Verdict(
            model.CredentialCheckOutcome.MISSING,
            model.CredentialSourceKind.NONE,
            checked,
        ),
    )


def _winner_is_a_cargo_home_file(sources_result: TokenSourceResult) -> bool:
    """Return whether the winning token came from a Cargo-home-sensitive file."""
    return sources_result.winner in _CARGO_HOME_SENSITIVE_KINDS


def _relative_home_result(
    sources: model.RegistrySources,
    checked: cabc.Sequence[model.CredentialSourceCheck],
) -> model.RegistryCredentialCheck:
    """Return the indeterminate result a relative ``CARGO_HOME`` implies.

    Cargo resolves a relative ``CARGO_HOME`` against the staged crate
    directory, so the files this check read under the source tree are not the
    files Cargo will read. Their staged counterparts cannot be proved absent
    before staging, so every answer that depended on them is indeterminate.
    Configuration paths do not depend on ``CARGO_HOME``, but a configuration
    token is only as good as the file Cargo reads, which staging may omit.

    Returns
    -------
    model.RegistryCredentialCheck
        An ``indeterminate`` result whose file-derived sources are restated as
        unverified.
    """
    rewritten = [
        _unverified_check(source)
        if source.kind in _CARGO_HOME_SENSITIVE_KINDS
        else source
        for source in checked
    ]
    rewritten.append(
        model.CredentialSourceCheck(
            model.CredentialSourceKind.CREDENTIALS_FILE,
            f"relative CARGO_HOME resolved as {sources.cargo_home}",
            model.CredentialSourceState.UNVERIFIED,
        )
    )
    return _result(
        sources,
        _Verdict(
            model.CredentialCheckOutcome.INDETERMINATE,
            model.CredentialSourceKind.CREDENTIALS_FILE,
            rewritten,
        ),
    )


def _provider_check(provider: tuple[str, ...]) -> model.CredentialSourceCheck:
    """Return the checked-source entry for a configured credential provider."""
    return model.CredentialSourceCheck(
        model.CredentialSourceKind.PROVIDER,
        f"credential provider {publish_cargo_config.provider_identifier(provider)}",
        model.CredentialSourceState.CONFIGURED,
    )


def _first_tokenless_fallback(
    remaining: cabc.Sequence[tuple[str, ...]],
) -> tuple[str, ...] | None:
    """Return the first provider Cargo could fall back to, excluding repeats."""
    for provider in remaining:
        if (
            publish_cargo_config.provider_identifier(provider)
            != CARGO_PLAINTEXT_PROVIDER
        ):
            return provider
    return None


def _unverified_check(
    source: model.CredentialSourceCheck,
) -> model.CredentialSourceCheck:
    """Return ``source`` restated as unverified for a relative Cargo home."""
    return model.CredentialSourceCheck(
        source.kind, source.identifier, model.CredentialSourceState.UNVERIFIED
    )


def _deferred_check(
    sources: model.RegistrySources, provider: tuple[str, ...]
) -> model.RegistryCredentialCheck:
    """Return a result that defers to a credential provider lading cannot run."""
    return _result(
        sources,
        _Verdict(
            model.CredentialCheckOutcome.PROVIDER_DEFERRED,
            model.CredentialSourceKind.PROVIDER,
            (_provider_check(provider),),
        ),
    )


@dc.dataclass(frozen=True, slots=True)
class _Verdict:
    """One registry's decided outcome and the evidence behind it."""

    outcome: model.CredentialCheckOutcome
    source: model.CredentialSourceKind
    checked: cabc.Sequence[model.CredentialSourceCheck]
    failure_source: model.CredentialSourceKind | None = None


def _result(
    sources: model.RegistrySources, verdict: _Verdict
) -> model.RegistryCredentialCheck:
    """Assemble one registry result from the shared source context."""
    return model.RegistryCredentialCheck(
        registry=sources.registry,
        outcome=verdict.outcome,
        source=verdict.source,
        cargo_home=sources.cargo_home,
        cargo_home_is_relative=sources.cargo_home_is_relative,
        credentials_path=sources.credentials.path,
        checked_sources=tuple(verdict.checked),
        failure_source=verdict.failure_source,
        crate=sources.crate,
    )


__all__ = ["check_registry"]
