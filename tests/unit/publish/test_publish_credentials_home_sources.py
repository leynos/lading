"""Tests for how a relative Cargo home affects credential sources."""

from pathlib import Path

from lading.commands.publish_credentials import (
    CredentialCheckOutcome,
    CredentialSourceKind,
    CredentialSourceState,
)

from .conftest import make_config, make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    write_credentials,
)


def test_relative_cargo_home_token_is_unverified_not_found(tmp_path: Path) -> None:
    """A token in a relative home's source-side file is not a token Cargo sees.

    Cargo resolves ``CARGO_HOME`` against the staged crate directory. With the
    home staged out, the file this check read is absent where Cargo runs, so
    reporting ``found`` would let a live publish proceed to the upload and fail
    there.
    """
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha")
    relative_home = crate.root_path / "cargo-home"
    relative_home.mkdir()
    write_credentials(relative_home, '[registry]\ntoken = "source-side-token"\n')
    workspace = make_workspace(root, crate)
    stage_exclude = ("alpha/cargo-home",)

    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            workspace=workspace,
            configuration=make_config(stage_exclude=stage_exclude),
            environ={"CARGO_HOME": "cargo-home"},
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "a relative home's source-side token must not be reported as found"
    )
    assert all(
        source.state is not CredentialSourceState.FOUND
        for source in check.checked_sources
        if source.kind is CredentialSourceKind.CREDENTIALS_FILE
    ), "the credentials file must not be reported found"


def test_relative_cargo_home_does_not_call_configuration_found(tmp_path: Path) -> None:
    """A relative home leaves a configuration token unverified, not found.

    The configuration path does not depend on ``CARGO_HOME``, but the file
    Cargo reads is the staged copy, which staging may omit. Reporting it found
    would name credentials the live check has not confirmed.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config='[registry]\ntoken = "source-side-token"\n',
            environ={"CARGO_HOME": "relative-cargo-home"},
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "a relative home must leave the result indeterminate"
    )
    assert all(
        source.state is not CredentialSourceState.FOUND
        for source in check.checked_sources
    ), "no source may be reported found when the staged location is unverified"
    assert any(
        source.kind is CredentialSourceKind.CONFIGURATION
        and source.state is CredentialSourceState.UNVERIFIED
        for source in check.checked_sources
    ), "the configuration evidence must be restated as unverified"
    assert not any("token" in source.identifier for source in check.checked_sources), (
        "identifiers must name files, never token values"
    )
