"""Snapshot tests for the credential check's operator-facing text.

The credential failure and the late hint are fixed-text contracts an operator
may match on, so their exact layout is captured here. Every path is replaced
with a stable placeholder first, so the snapshots do not churn with the
temporary directory a test happens to use.
"""

import typing as typ
from pathlib import Path

import pytest

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

from lading.commands.publish_credential_model import (
    CredentialCheckOutcome,
    CredentialCheckReport,
    CredentialSourceCheck,
    CredentialSourceKind,
    CredentialSourceState,
    RegistryCredentialCheck,
)
from lading.commands.publish_credential_report import (
    emit_report,
    format_credentials_error,
    format_missing_token_hint,
)

_CARGO_HOME = Path("/snapshot-work/cargo-home")
_WORKSPACE = Path("/snapshot-work/workspace")
_PLACEHOLDER = "<tmp>/snapshot-work"


def _stable(text: str) -> str:
    """Replace the run's temporary paths with one placeholder."""
    return (
        text
        .replace(_PLACEHOLDER, "<cargo-home>")
        .replace(str(_CARGO_HOME), "<cargo-home>")
        .replace(str(_WORKSPACE), "<workspace>")
    )


def _check(
    *,
    registry: str = "crates-io",
    crate: str | None = None,
    relative: bool = False,
) -> RegistryCredentialCheck:
    """Return one missing check with stable paths and its checked sources."""
    variable = (
        "CARGO_REGISTRY_TOKEN"
        if registry == "crates-io"
        else (f"CARGO_REGISTRIES_{registry.upper().replace('-', '_')}_TOKEN")
    )
    return RegistryCredentialCheck(
        registry=registry,
        outcome=CredentialCheckOutcome.MISSING,
        source=CredentialSourceKind.NONE,
        cargo_home=_CARGO_HOME,
        cargo_home_is_relative=relative,
        credentials_path=_CARGO_HOME / "credentials.toml",
        checked_sources=(
            CredentialSourceCheck(
                CredentialSourceKind.ENVIRONMENT,
                f"environment variable {variable}",
                CredentialSourceState.ABSENT,
            ),
            CredentialSourceCheck(
                CredentialSourceKind.CREDENTIALS_FILE,
                f"credentials file {_CARGO_HOME / 'credentials.toml'}",
                CredentialSourceState.ABSENT,
            ),
            CredentialSourceCheck(
                CredentialSourceKind.CONFIGURATION,
                "Cargo configuration files",
                CredentialSourceState.ABSENT,
            ),
        ),
        crate=crate,
    )


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(_check(), id="crates-io"),
        pytest.param(_check(registry="internal", crate="beta"), id="named-crate"),
        pytest.param(_check(relative=True), id="relative-home"),
    ],
)
def test_missing_credentials_error_snapshot(
    check: RegistryCredentialCheck, snapshot: SnapshotAssertion
) -> None:
    """The failure text is fixed for each missing-credential shape."""
    assert _stable(format_credentials_error([check])) == snapshot(), (
        "the failure text must keep its snapshot layout"
    )


@pytest.mark.parametrize(
    "cargo_home",
    [
        pytest.param(str(_CARGO_HOME), id="absolute"),
        pytest.param("cargo-home", id="relative"),
    ],
)
def test_missing_token_hint_snapshot(
    cargo_home: str, tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """The late hint is fixed for absolute and relative Cargo homes."""
    rendered = format_missing_token_hint(
        _WORKSPACE / "alpha", {"CARGO_HOME": cargo_home}
    )
    assert _stable(rendered).replace(str(_WORKSPACE), "<workspace>") == snapshot(), (
        "the hint must keep its snapshot layout"
    )


def test_credential_report_log_lines_snapshot(
    caplog: pytest.LogCaptureFixture, snapshot: SnapshotAssertion
) -> None:
    """A mixed report's log lines are fixed, with paths and tokens redacted."""
    report = CredentialCheckReport(
        checks=(
            RegistryCredentialCheck(
                registry="crates-io",
                outcome=CredentialCheckOutcome.FOUND,
                source=CredentialSourceKind.ENVIRONMENT,
                cargo_home=_CARGO_HOME,
                cargo_home_is_relative=False,
                credentials_path=_CARGO_HOME / "credentials.toml",
                checked_sources=(
                    CredentialSourceCheck(
                        CredentialSourceKind.ENVIRONMENT,
                        "environment variable CARGO_REGISTRY_TOKEN",
                        CredentialSourceState.FOUND,
                    ),
                ),
            ),
            RegistryCredentialCheck(
                registry="internal",
                outcome=CredentialCheckOutcome.PROVIDER_DEFERRED,
                source=CredentialSourceKind.PROVIDER,
                cargo_home=_CARGO_HOME,
                cargo_home_is_relative=False,
                credentials_path=_CARGO_HOME / "credentials.toml",
                checked_sources=(
                    CredentialSourceCheck(
                        CredentialSourceKind.PROVIDER,
                        "credential provider cargo:libsecret",
                        CredentialSourceState.CONFIGURED,
                    ),
                ),
            ),
        ),
        registry_restrictions_inspected=True,
    )

    with caplog.at_level("INFO"):
        emit_report(report)

    assert _stable("\n".join(record.getMessage() for record in caplog.records)) == (
        snapshot()
    ), "the report log lines must keep their snapshot layout"
