"""Check every token source Cargo consults for one registry.

This module owns the source walk that
:mod:`lading.commands.publish_credential_checks` turns into an outcome. It
checks the environment variable, the credentials file, and each configuration
file in Cargo's order, and reports which source won or which one made the
answer uncertain.

The walk never retains a token value: every result records presence only.

Examples
--------
>>> from pathlib import Path
>>> from lading.commands.publish_cargo_config import (
...     discover_cargo_configuration,
... )
>>> from lading.commands.publish_cargo_files import discover_credential_file
>>> from lading.commands.publish_credential_model import RegistrySources
>>> from lading.commands.publish_credential_sources import scan_token_sources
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
>>> scan_token_sources(sources).winner.value
'environment'
"""

import dataclasses as dc
import typing as typ

from lading.commands import (
    publish_cargo_config,
    publish_cargo_providers,
    publish_cargo_tokens,
)
from lading.commands import publish_credential_model as model
from lading.commands.publish_cargo_files import FileReadStatus

if typ.TYPE_CHECKING:
    from lading.commands.publish_cargo_model import CargoConfigLayer


@dc.dataclass(frozen=True, slots=True)
class TokenSourceResult:
    """What checking every token source found for one registry.

    Attributes
    ----------
    checked : tuple[model.CredentialSourceCheck, ...]
        Every source examined, in the order Cargo consults them.
    winner : model.CredentialSourceKind | None
        Category of the source that supplied a token, or :data:`None` when
        none did.
    failure : model.CredentialSourceKind | None
        Category of the source whose read failed, or :data:`None`.
    indeterminate : model.CredentialSourceKind | None
        Category of the source that prevents a definitive answer, or
        :data:`None` when the absence is definitive.
    """

    checked: tuple[model.CredentialSourceCheck, ...]
    winner: model.CredentialSourceKind | None
    failure: model.CredentialSourceKind | None
    indeterminate: model.CredentialSourceKind | None


def scan_token_sources(sources: model.RegistrySources) -> TokenSourceResult:
    """Check every token source and report the winner or the uncertainty.

    Parameters
    ----------
    sources : model.RegistrySources
        The registry name and the Cargo views consulted for it.

    Returns
    -------
    TokenSourceResult
        The sources examined, the winning kind when one supplied a token, and
        the failure or uncertainty that prevents a definitive answer.
    """
    checked: list[model.CredentialSourceCheck] = []
    # Cargo knows the target's index URL, not necessarily its name, and
    # resolves the credential name by that URL before reading a token. The
    # publication name stays in the identifiers operators read.
    credential_name = publish_cargo_providers.effective_registry_name(
        sources.registry, sources.configuration, sources.environ
    )
    variable = publish_cargo_config.registry_token_variable(credential_name)
    environment_present = publish_cargo_tokens.environment_token_present(
        credential_name, sources.environ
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
        return TokenSourceResult(
            tuple(checked), model.CredentialSourceKind.ENVIRONMENT, None, None
        )
    credentials_state = _credentials_file_state(sources, credential_name)
    checked.append(
        model.CredentialSourceCheck(
            model.CredentialSourceKind.CREDENTIALS_FILE,
            f"credentials file {sources.credentials.path}",
            credentials_state,
        )
    )
    if credentials_state is model.CredentialSourceState.FOUND:
        return TokenSourceResult(
            tuple(checked), model.CredentialSourceKind.CREDENTIALS_FILE, None, None
        )
    config_checks, token_found, failure = _config_source_checks(
        sources, credential_name
    )
    checked.extend(config_checks)
    if token_found:
        return TokenSourceResult(
            tuple(checked), model.CredentialSourceKind.CONFIGURATION, None, None
        )
    if failure is not None:
        return TokenSourceResult(tuple(checked), None, failure, failure)
    if credentials_state is not model.CredentialSourceState.ABSENT:
        # An unreadable or malformed credentials file may hold a token, so its
        # state prevents a definitive "missing" answer.
        kind = model.CredentialSourceKind.CREDENTIALS_FILE
        return TokenSourceResult(tuple(checked), None, None, kind)
    return TokenSourceResult(tuple(checked), None, None, None)


def _credentials_file_state(
    sources: model.RegistrySources, registry: str
) -> model.CredentialSourceState:
    """Return the credentials file's contribution to the check."""
    match sources.credentials.status:
        case FileReadStatus.UNREADABLE:
            return model.CredentialSourceState.UNREADABLE
        case FileReadStatus.MALFORMED:
            return model.CredentialSourceState.MALFORMED
        case _:
            found = publish_cargo_tokens.credential_file_token_present(
                registry, sources.credentials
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
    sources: model.RegistrySources, registry: str
) -> tuple[list[model.CredentialSourceCheck], bool, model.CredentialSourceKind | None]:
    """Return per-file configuration checks and whether any file has a token."""
    checks: list[model.CredentialSourceCheck] = []
    winner_found = False
    failure: model.CredentialSourceKind | None = None
    for layer in reversed(sources.configuration.layers):
        outcome = _layer_outcome(layer, registry, winner_found=winner_found)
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


__all__ = ["TokenSourceResult", "scan_token_sources"]
