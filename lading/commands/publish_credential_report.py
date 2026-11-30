"""Operator-facing reporting for the live publish credential check.

The resolver in :mod:`lading.commands.publish_credentials` is a pure query.
This module turns its report into the log lines, the bounded
``publish.credentials.check`` counter, and the failure message an operator
sees. Keeping reporting separate keeps the policy module small and gives the
message and metric labels one owner.

Token values never reach this module: the report records presence and source
identifiers only.

Examples
--------
>>> from lading.commands.publish_credential_report import (
...     PUBLISH_CREDENTIALS_CHECK_METRIC,
... )
>>> PUBLISH_CREDENTIALS_CHECK_METRIC
'publish.credentials.check'
"""

import collections.abc as cabc
import logging
import os
from pathlib import Path

from lading.commands import publish_cargo_config
from lading.commands.publish_cargo_home import resolve_cargo_home
from lading.commands.publish_credential_model import (
    CredentialCheckOutcome,
    CredentialCheckReport,
    CredentialSourceState,
    RegistryCredentialCheck,
)
from lading.utils import metrics

LOGGER = logging.getLogger(__name__)

PUBLISH_CREDENTIALS_CHECK_METRIC = "publish.credentials.check"


def emit_report(report: CredentialCheckReport) -> None:
    """Warn about a relative home, then count and log every registry check.

    Parameters
    ----------
    report : CredentialCheckReport
        The completed credential report.
    """
    _warn_relative_cargo_home(report)
    for check in report.checks:
        metrics.increment_counter(
            PUBLISH_CREDENTIALS_CHECK_METRIC,
            outcome=check.outcome.value,
            source=check.source.value,
        )
        _log_check(check)


def _warn_relative_cargo_home(report: CredentialCheckReport) -> None:
    """Warn once when a relative ``CARGO_HOME`` was resolved."""
    relative = next(
        (check for check in report.checks if check.cargo_home_is_relative), None
    )
    if relative is None:
        return
    LOGGER.warning(
        "CARGO_HOME is a relative path; lading resolved it as %s against the "
        "publishable crate directory (or the workspace root when no crate is "
        "known). Cargo resolves it against each command's working directory, "
        "which during publication is the staged crate directory. Set an "
        "absolute CARGO_HOME so both agree.",
        relative.cargo_home,
    )


def _log_check(check: RegistryCredentialCheck) -> None:
    """Log one registry check at its operator-facing level."""
    match check.outcome:
        case CredentialCheckOutcome.FOUND:
            _log_credential_summary(check, _found_summary(check))
        case CredentialCheckOutcome.PROVIDER_DEFERRED:
            _log_credential_summary(check, _deferred_summary(check))
        case CredentialCheckOutcome.INDETERMINATE:
            LOGGER.warning(
                "Could not determine registry credentials for %s because %s "
                "could not be read; continuing because Cargo may still resolve "
                "a credential (CARGO_HOME: %s)",
                check.registry,
                _failed_identifier(check),
                check.cargo_home,
            )
            _log_known_provenance(check)
        case _:
            LOGGER.debug(
                "Registry credential check for %s: %s",
                check.registry,
                check.outcome.value,
            )


def _log_credential_summary(check: RegistryCredentialCheck, summary: str) -> None:
    """Log one granted credential summary with its effective Cargo home."""
    LOGGER.info(
        "Registry credentials for %s: %s (CARGO_HOME: %s)",
        check.registry,
        summary,
        check.cargo_home,
    )


def _found_summary(check: RegistryCredentialCheck) -> str:
    """Return the found-source summary, naming any deferred provider."""
    found = ", ".join(_identifiers_in_state(check, CredentialSourceState.FOUND))
    deferred = _identifiers_in_state(check, CredentialSourceState.CONFIGURED)
    suffix = (
        f"; also deferred to {', '.join(deferred)} for another crate"
        if deferred
        else ""
    )
    return f"found in {found}{suffix}"


def _deferred_summary(check: RegistryCredentialCheck) -> str:
    """Return the deferred-provider summary."""
    deferred = _identifiers_in_state(check, CredentialSourceState.CONFIGURED)
    names = ", ".join(deferred) or "an unrecorded provider"
    return f"deferred to {names}, which Cargo will invoke"


def _log_known_provenance(check: RegistryCredentialCheck) -> None:
    """Log sources another crate proved while this check is indeterminate."""
    found = _identifiers_in_state(check, CredentialSourceState.FOUND)
    deferred = _identifiers_in_state(check, CredentialSourceState.CONFIGURED)
    if not found and not deferred:
        return
    details = []
    if found:
        details.append(f"found in {', '.join(found)}")
    if deferred:
        details.append(f"deferred to {', '.join(deferred)}")
    LOGGER.info(
        "Registry credentials for %s: also %s for another crate (CARGO_HOME: %s)",
        check.registry,
        "; ".join(details),
        check.cargo_home,
    )


def _failed_identifier(check: RegistryCredentialCheck) -> str:
    """Return the identifier of the unreadable or malformed source."""
    for state in (
        CredentialSourceState.UNREADABLE,
        CredentialSourceState.MALFORMED,
        CredentialSourceState.UNVERIFIED,
    ):
        identifiers = _identifiers_in_state(check, state)
        if identifiers:
            return identifiers[0]
    return "an unrecorded source"


def _identifiers_in_state(
    check: RegistryCredentialCheck, state: CredentialSourceState
) -> tuple[str, ...]:
    """Return every source identifier recorded with ``state``."""
    return tuple(
        source.identifier for source in check.checked_sources if source.state is state
    )


def format_credentials_error(
    checks: cabc.Sequence[RegistryCredentialCheck],
) -> str:
    """Render the fixed-text failure naming sources and the Cargo home."""
    ordered = sorted(checks, key=lambda check: check.registry)
    registries = ", ".join(check.registry for check in ordered)
    lines = [f"No Cargo registry credentials are available for: {registries}."]
    for check in ordered:
        lines.extend(("", f"Registry {check.registry}:"))
        lines.extend(
            f"  - {source.identifier}: {source.state.value}"
            for source in check.checked_sources
        )
        relative = (
            " (resolved from a relative CARGO_HOME)"
            if check.cargo_home_is_relative
            else ""
        )
        lines.append(f"  Effective CARGO_HOME: {check.cargo_home}{relative}")
        lines.append(f"  {_remediation(check)}")
    return "\n".join(lines)


def _remediation(check: RegistryCredentialCheck) -> str:
    """Return the registry-specific authentication remediation."""
    variable = publish_cargo_config.registry_token_variable(check.registry)
    return (
        f"To authenticate, run `cargo login --registry {check.registry}`, "
        f"set {variable}, or add a token to {check.credentials_path}."
    )


__all__ = [
    "PUBLISH_CREDENTIALS_CHECK_METRIC",
    "emit_report",
    "format_credentials_error",
    "format_missing_token_hint",
]


def format_missing_token_hint(crate_root: Path) -> str:
    """Return the remediation hint for Cargo's missing-token failure.

    The hint resolves ``CARGO_HOME`` against the staged crate directory
    because that is Cargo's working directory for ``cargo publish``; a
    relative value therefore names a different directory than the workspace
    root the pre-flight check used.

    Parameters
    ----------
    crate_root : Path
        Staged crate directory the ``cargo publish`` invocation ran in.

    Returns
    -------
    str
        Operator-facing text naming the effective ``CARGO_HOME`` and the
        authentication routes Cargo accepts.
    """
    cargo_home, is_relative = resolve_cargo_home(os.environ, base=crate_root)
    relative_note = (
        " (resolved from the relative CARGO_HOME against the staged crate directory)"
        if is_relative
        else ""
    )
    return (
        "Cargo reported that no registry token was found. Cargo used "
        f"CARGO_HOME {cargo_home}{relative_note}. Run `cargo login` to store a "
        "token there, or set CARGO_REGISTRY_TOKEN (or the registry-specific "
        "CARGO_REGISTRIES_<NAME>_TOKEN variable) for a non-interactive publish. "
        "If the token is stored in another Cargo home, set an absolute "
        "CARGO_HOME so Cargo and lading look in the same place."
    )
