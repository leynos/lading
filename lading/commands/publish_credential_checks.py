"""Resolve one registry's credentials against Cargo's documented sources.

This module owns the per-registry decision. It walks the provider chain that
:mod:`lading.commands.publish_cargo_config` resolves, checks the token sources
in Cargo's documented order, and returns a frozen result that records every
source examined.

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
import typing as typ

from lading.commands import publish_cargo_config, publish_cargo_tokens
from lading.commands import publish_credential_model as model
from lading.commands.publish_cargo_config import CARGO_PLAINTEXT_PROVIDER
from lading.commands.publish_cargo_files import FileReadStatus

if typ.TYPE_CHECKING:
    from lading.commands.publish_cargo_model import CargoConfigLayer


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
    chain = publish_cargo_config.resolve_provider_chain(
        sources.registry, sources.configuration, sources.environ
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
    checked, found, indeterminate = _token_source_checks(sources)
    if found is not None:
        return _result(sources, model.CredentialCheckOutcome.FOUND, found, checked)
    fallback = _first_tokenless_fallback(remaining)
    if fallback is not None:
        checked.append(_provider_check(fallback))
        return _result(
            sources,
            model.CredentialCheckOutcome.PROVIDER_DEFERRED,
            model.CredentialSourceKind.PROVIDER,
            checked,
        )
    if indeterminate is not None:
        return _result(
            sources, model.CredentialCheckOutcome.INDETERMINATE, indeterminate, checked
        )
    if sources.cargo_home_is_relative:
        # Cargo resolves a relative CARGO_HOME against the staged crate
        # directory. Its contents there cannot be proved absent before
        # staging, so this is not a definitive missing result.
        checked.append(
            model.CredentialSourceCheck(
                model.CredentialSourceKind.CREDENTIALS_FILE,
                f"relative CARGO_HOME resolved as {sources.cargo_home}",
                model.CredentialSourceState.UNVERIFIED,
            )
        )
        return _result(
            sources,
            model.CredentialCheckOutcome.INDETERMINATE,
            model.CredentialSourceKind.CREDENTIALS_FILE,
            checked,
        )
    return _result(
        sources,
        model.CredentialCheckOutcome.MISSING,
        model.CredentialSourceKind.NONE,
        checked,
    )


def _token_source_checks(
    sources: model.RegistrySources,
) -> tuple[
    list[model.CredentialSourceCheck],
    model.CredentialSourceKind | None,
    model.CredentialSourceKind | None,
]:
    """Check every token source and report the winner or the indeterminate cause."""
    checked: list[model.CredentialSourceCheck] = []
    variable = publish_cargo_config.registry_token_variable(sources.registry)
    environment_present = publish_cargo_tokens.environment_token_present(
        sources.registry, sources.environ
    )
    checked.append(
        model.CredentialSourceCheck(
            model.CredentialSourceKind.ENVIRONMENT,
            f"environment variable {variable}",
            model.CredentialSourceState.FOUND
            if environment_present
            else model.CredentialSourceState.ABSENT,
        )
    )
    if environment_present:
        return checked, model.CredentialSourceKind.ENVIRONMENT, None
    credentials_state = _credentials_file_state(sources)
    checked.append(
        model.CredentialSourceCheck(
            model.CredentialSourceKind.CREDENTIALS_FILE,
            f"credentials file {sources.credentials.path}",
            credentials_state,
        )
    )
    if credentials_state is model.CredentialSourceState.FOUND:
        return checked, model.CredentialSourceKind.CREDENTIALS_FILE, None
    config_checks, token_found, failure = _config_source_checks(sources)
    checked.extend(config_checks)
    if token_found:
        return checked, model.CredentialSourceKind.CONFIGURATION, None
    if failure is not None:
        return checked, None, failure
    if credentials_state is not model.CredentialSourceState.ABSENT:
        # An unreadable or malformed credentials file may hold a token, so its
        # state prevents a definitive "missing" answer.
        return checked, None, model.CredentialSourceKind.CREDENTIALS_FILE
    return checked, None, None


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


def _credentials_file_state(
    sources: model.RegistrySources,
) -> model.CredentialSourceState:
    """Return the credentials file's contribution to the check."""
    match sources.credentials.status:
        case FileReadStatus.UNREADABLE:
            return model.CredentialSourceState.UNREADABLE
        case FileReadStatus.MALFORMED:
            return model.CredentialSourceState.MALFORMED
        case _:
            found = publish_cargo_tokens.credential_file_token_present(
                sources.registry, sources.credentials
            )
            return (
                model.CredentialSourceState.FOUND
                if found
                else model.CredentialSourceState.ABSENT
            )


_CONFIGURATION_FAILURE_STATES: dict[FileReadStatus, model.CredentialSourceState] = {
    FileReadStatus.UNREADABLE: model.CredentialSourceState.UNREADABLE,
    FileReadStatus.MALFORMED: model.CredentialSourceState.MALFORMED,
}


@dc.dataclass(frozen=True, slots=True)
class _LayerOutcome:
    """What one configuration layer contributes to the token check."""

    state: model.CredentialSourceState | None
    failure: bool = False
    winner: bool = False


def _config_source_checks(
    sources: model.RegistrySources,
) -> tuple[list[model.CredentialSourceCheck], bool, model.CredentialSourceKind | None]:
    """Return per-file configuration checks and whether any file has a token."""
    checks: list[model.CredentialSourceCheck] = []
    winner_found = False
    failure: model.CredentialSourceKind | None = None
    for layer in reversed(sources.configuration.layers):
        outcome = _layer_outcome(layer, sources.registry, winner_found=winner_found)
        if outcome.failure:
            failure = model.CredentialSourceKind.CONFIGURATION
        if outcome.winner:
            winner_found = True
        if outcome.state is not None:
            checks.append(
                _configuration_check(
                    f"Cargo configuration file {layer.path}", outcome.state
                )
            )
    if not checks:
        checks.append(
            _configuration_check(
                "Cargo configuration files", model.CredentialSourceState.ABSENT
            )
        )
    return checks, winner_found, failure


def _layer_outcome(
    layer: CargoConfigLayer, registry: str, *, winner_found: bool
) -> _LayerOutcome:
    """Return one configuration layer's contribution to the token check."""
    failure_state = _CONFIGURATION_FAILURE_STATES.get(layer.status)
    if failure_state is not None:
        return _LayerOutcome(failure_state, failure=True)
    if layer.status is not FileReadStatus.READ:
        return _LayerOutcome(None)
    found = publish_cargo_tokens.layer_token_present(layer, registry)
    if found and not winner_found:
        return _LayerOutcome(model.CredentialSourceState.FOUND, winner=True)
    if found:
        return _LayerOutcome(model.CredentialSourceState.SHADOWED)
    return _LayerOutcome(model.CredentialSourceState.ABSENT)


def _configuration_check(
    identifier: str, state: model.CredentialSourceState
) -> model.CredentialSourceCheck:
    """Return a configuration-file source check with ``state``."""
    return model.CredentialSourceCheck(
        model.CredentialSourceKind.CONFIGURATION, identifier, state
    )


def _deferred_check(
    sources: model.RegistrySources, provider: tuple[str, ...]
) -> model.RegistryCredentialCheck:
    """Return a result that defers to a credential provider lading cannot run."""
    return _result(
        sources,
        model.CredentialCheckOutcome.PROVIDER_DEFERRED,
        model.CredentialSourceKind.PROVIDER,
        (_provider_check(provider),),
    )


def _result(
    sources: model.RegistrySources,
    outcome: model.CredentialCheckOutcome,
    source: model.CredentialSourceKind,
    checked: cabc.Sequence[model.CredentialSourceCheck],
) -> model.RegistryCredentialCheck:
    """Assemble one registry result from the shared source context."""
    return model.RegistryCredentialCheck(
        registry=sources.registry,
        outcome=outcome,
        source=source,
        cargo_home=sources.cargo_home,
        cargo_home_is_relative=sources.cargo_home_is_relative,
        credentials_path=sources.credentials.path,
        checked_sources=tuple(checked),
    )


__all__ = ["check_registry"]
