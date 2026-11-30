"""Tests for per-crate provenance in the publish credential check."""

import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands.publish_credential_report import emit_report
from lading.commands.publish_credentials import (
    CredentialCheckOutcome,
    CredentialSourceKind,
    CredentialSourceState,
    RegistryCredentialCheck,
)

from .conftest import make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    source_states,
    write_workspace_config,
)

if typ.TYPE_CHECKING:
    from lading.workspace import WorkspaceGraph


def test_member_provider_outranks_the_staging_parent(tmp_path: Path) -> None:
    """The staged member configuration wins over the staging parent's."""
    staging_parent = tmp_path / "build"
    write_workspace_config(
        staging_parent, '[registry]\ncredential-provider = "cargo:libsecret"\n'
    )
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha")
    write_workspace_config(
        crate.root_path, '[registry]\ncredential-provider = "cargo:token"\n'
    )
    workspace = make_workspace(root, crate)

    report, _root, _home = run_check(
        tmp_path, CheckSetup(workspace=workspace, staging_parent=staging_parent)
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.MISSING, (
        "the member's cargo:token provider must outrank the staging parent's provider"
    )


def test_sibling_crate_configuration_does_not_supply_another_crate(
    tmp_path: Path,
) -> None:
    """A token in one sibling's configuration does not authenticate the other."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    write_workspace_config(
        alpha.root_path, '[registries.internal]\ntoken = "alpha-token"\n'
    )
    workspace = make_workspace(root, alpha, beta)

    report, _root, _home = run_check(tmp_path, CheckSetup(workspace=workspace))

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.MISSING, (
        "beta has no token and must not borrow alpha's configuration"
    )


def test_each_sibling_resolves_its_own_member_configuration(tmp_path: Path) -> None:
    """When every sibling configures its own token, the registry is found."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    write_workspace_config(
        alpha.root_path, '[registries.internal]\ntoken = "alpha-token"\n'
    )
    write_workspace_config(
        beta.root_path, '[registries.internal]\ntoken = "beta-token"\n'
    )
    workspace = make_workspace(root, alpha, beta)

    report, _root, _home = run_check(tmp_path, CheckSetup(workspace=workspace))

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "both siblings' member tokens must be considered"


def _logged_check(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    workspace: WorkspaceGraph,
) -> tuple[RegistryCredentialCheck, str]:
    """Run the check, emit its report, and return it with the rendered log."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(workspace=workspace),
    )
    check = single_check(report)
    with caplog.at_level(
        logging.INFO, logger="lading.commands.publish_credential_report"
    ):
        emit_report(report)
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    return check, rendered


def test_each_winning_source_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Two crates' distinct winning sources are both named in the log."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    alpha_config = write_workspace_config(
        alpha.root_path, '[registries.internal]\ntoken = "alpha-token"\n'
    )
    beta_config = write_workspace_config(
        beta.root_path, '[registries.internal]\ntoken = "beta-token"\n'
    )
    workspace = make_workspace(root, alpha, beta)

    _check, rendered = _logged_check(tmp_path, caplog, workspace)

    assert f"Cargo configuration file {alpha_config}" in rendered, (
        "alpha's winning source must be logged"
    )
    assert f"Cargo configuration file {beta_config}" in rendered, (
        "beta's winning source must be logged"
    )


@dc.dataclass(frozen=True, slots=True)
class _ProvenanceCase:
    """One multi-crate provenance scenario for the logging test."""

    alpha_body: str
    beta_body: str
    expected_outcome: CredentialCheckOutcome
    expect_alpha_source: bool
    expected_fragments: tuple[str, ...]


_PROVENANCE_CASES = (
    pytest.param(
        _ProvenanceCase(
            alpha_body='[registries.internal]\ntoken = "alpha-token"\n',
            beta_body=(
                '[registries.internal]\ncredential-provider = "cargo:libsecret"\n'
            ),
            expected_outcome=CredentialCheckOutcome.FOUND,
            expect_alpha_source=True,
            expected_fragments=("credential provider cargo:libsecret",),
        ),
        id="mixed-found-and-deferred",
    ),
    pytest.param(
        _ProvenanceCase(
            alpha_body=(
                '[registries.internal]\ncredential-provider = "cargo:libsecret"\n'
            ),
            beta_body=(
                '[registries.internal]\ncredential-provider = "cargo:macos-keychain"\n'
            ),
            expected_outcome=CredentialCheckOutcome.PROVIDER_DEFERRED,
            expect_alpha_source=False,
            expected_fragments=(
                "credential provider cargo:libsecret",
                "credential provider cargo:macos-keychain",
            ),
        ),
        id="two-deferred-providers",
    ),
)


@pytest.mark.parametrize("case", _PROVENANCE_CASES)
def test_multi_crate_provenance_is_logged(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    case: _ProvenanceCase,
) -> None:
    """Every contributing crate's provenance is reported for one registry."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    alpha_config = write_workspace_config(alpha.root_path, case.alpha_body)
    write_workspace_config(beta.root_path, case.beta_body)
    workspace = make_workspace(root, alpha, beta)

    check, rendered = _logged_check(tmp_path, caplog, workspace)

    assert check.outcome is case.expected_outcome, (
        "the merged outcome must reflect the strongest per-crate result"
    )
    if case.expect_alpha_source:
        assert f"Cargo configuration file {alpha_config}" in rendered, (
            "alpha's winning token source must be logged"
        )
    for fragment in case.expected_fragments:
        assert fragment in rendered, f"{fragment!r} must be logged"


def test_shadowed_configuration_token_is_not_the_winning_source(
    tmp_path: Path,
) -> None:
    """Only the highest-precedence configuration token is the winning source."""
    root = tmp_path / "workspace"
    root.mkdir()
    root_config = write_workspace_config(
        root, '[registries.internal]\ntoken = "root-token"\n'
    )
    crate = crate_with_registries(root, "alpha", registries=("internal",))
    member_config = write_workspace_config(
        crate.root_path, '[registries.internal]\ntoken = "member-token"\n'
    )
    workspace = make_workspace(root, crate)

    report, _root, _home = run_check(tmp_path, CheckSetup(workspace=workspace))

    check = single_check(report)
    states = source_states(check)
    assert check.outcome is CredentialCheckOutcome.FOUND, (
        "the member token must be found"
    )
    assert states[f"Cargo configuration file {member_config}"] is (
        CredentialSourceState.FOUND
    ), "the deeper member file must be the winning source"
    assert states[f"Cargo configuration file {root_config}"] is (
        CredentialSourceState.SHADOWED
    ), "the lower-precedence root token must not be reported as a source"


def test_cross_crate_shadowed_token_is_still_a_winning_source(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A root token shadowed for one crate is still a source for another."""
    root = tmp_path / "workspace"
    root.mkdir()
    root_config = write_workspace_config(
        root, '[registries.internal]\ntoken = "root-token"\n'
    )
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    alpha_config = write_workspace_config(
        alpha.root_path, '[registries.internal]\ntoken = "alpha-token"\n'
    )
    workspace = make_workspace(root, alpha, beta)

    check, rendered = _logged_check(tmp_path, caplog, workspace)

    assert check.outcome is CredentialCheckOutcome.FOUND, "the registry must be found"
    assert f"Cargo configuration file {alpha_config}" in rendered, (
        "alpha's member token must be logged"
    )
    assert f"Cargo configuration file {root_config}" in rendered, (
        "the root token serving beta must not be lost to alpha's shadowing"
    )


def test_multiple_deferred_providers_are_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Two crates deferring to different providers name both providers."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    write_workspace_config(
        alpha.root_path,
        '[registries.internal]\ncredential-provider = "cargo:libsecret"\n',
    )
    write_workspace_config(
        beta.root_path,
        '[registries.internal]\ncredential-provider = "cargo:macos-keychain"\n',
    )
    workspace = make_workspace(root, alpha, beta)

    check, rendered = _logged_check(tmp_path, caplog, workspace)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "both crates defer to a provider"
    )
    assert "credential provider cargo:libsecret" in rendered, (
        "alpha's provider must be logged"
    )
    assert "credential provider cargo:macos-keychain" in rendered, (
        "beta's provider must be logged"
    )


@dc.dataclass(frozen=True, slots=True)
class _IndeterminateCase:
    """One mixed indeterminate/provenance scenario for the logging test."""

    alpha_body: str
    beta_body: str
    expected_fragment: str


_INDETERMINATE_CASES = (
    pytest.param(
        _IndeterminateCase(
            alpha_body='[registries.internal]\ntoken = "alpha-token"\n',
            beta_body="[registries.internal\nnot toml",
            expected_fragment="found in",
        ),
        id="found-and-indeterminate",
    ),
    pytest.param(
        _IndeterminateCase(
            alpha_body=(
                '[registries.internal]\ncredential-provider = "cargo:libsecret"\n'
            ),
            beta_body="[registries.internal\nnot toml",
            expected_fragment="deferred to",
        ),
        id="deferred-and-indeterminate",
    ),
)


@pytest.mark.parametrize("case", _INDETERMINATE_CASES)
def test_indeterminate_check_still_reports_known_provenance(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    case: _IndeterminateCase,
) -> None:
    """An indeterminate crate still lets a known source be logged."""
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    write_workspace_config(alpha.root_path, case.alpha_body)
    write_workspace_config(beta.root_path, case.beta_body)
    workspace = make_workspace(root, alpha, beta)

    check, rendered = _logged_check(tmp_path, caplog, workspace)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "a malformed sibling configuration must make the registry indeterminate"
    )
    assert "Could not determine registry credentials" in rendered, (
        "the indeterminate warning must still be logged"
    )
    assert f"also {case.expected_fragment}" in rendered, (
        "the known provenance must be logged beside the warning"
    )
