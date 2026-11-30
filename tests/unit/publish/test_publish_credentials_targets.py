"""Tests for target-registry selection and credential failure messages."""

from pathlib import Path

import pytest

from lading.commands import publish_cargo_config, publish_cargo_files
from lading.commands.publish_cargo_config import CRATES_IO_REGISTRY
from lading.commands.publish_credentials import (
    CredentialCheckOptions,
    CredentialCheckOutcome,
    CredentialSourceKind,
    check_publish_credentials,
    ensure_publish_credentials,
)
from lading.commands.publish_errors import PublishCredentialsError

from .conftest import make_config, make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    write_credentials,
    write_workspace_config,
)


def test_default_registry_comes_from_the_environment(tmp_path: Path) -> None:
    """CARGO_REGISTRY_DEFAULT overrides a conflicting registry.default."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config='[registry]\ndefault = "staging"\n',
            environ={"CARGO_REGISTRY_DEFAULT": "internal"},
        ),
    )

    assert single_check(report).registry == "internal", (
        "CARGO_REGISTRY_DEFAULT must outrank registry.default"
    )


def test_default_registry_comes_from_configuration(tmp_path: Path) -> None:
    """registry.default selects the registry when the environment is silent."""
    report, _root, _home = run_check(
        tmp_path, CheckSetup(config='[registry]\ndefault = "internal"\n')
    )

    assert single_check(report).registry == "internal", (
        "registry.default must select the target registry"
    )


def test_default_registry_falls_back_to_crates_io(tmp_path: Path) -> None:
    """An unconfigured workspace targets crates.io."""
    report, _root, _home = run_check(tmp_path, CheckSetup())

    assert single_check(report).registry == CRATES_IO_REGISTRY, (
        "an unconfigured workspace must target crates.io"
    )


def test_targets_derive_from_publishable_non_excluded_crates(
    tmp_path: Path,
) -> None:
    """Publishable crates choose their sole registry, or the default."""
    root = tmp_path / "workspace"
    root.mkdir()
    internal = crate_with_registries(root, "internal", registries=("internal",))
    defaulted = crate_with_registries(root, "defaulted")
    excluded = crate_with_registries(root, "excluded", registries=("other",))
    unpublished = crate_with_registries(
        root, "unpublished", publish=False, registries=("other",)
    )
    workspace = make_workspace(root, internal, defaulted, excluded, unpublished)
    configuration = make_config(exclude=("excluded",))

    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(workspace=workspace, configuration=configuration),
    )

    assert [check.registry for check in report.checks] == [
        "internal",
        CRATES_IO_REGISTRY,
    ], "targets must follow plan order and skip excluded or unpublished crates"
    assert report.registry_restrictions_inspected is True, (
        "the graph registry restrictions must be recorded as inspected"
    )


def test_empty_target_set_is_not_applicable(tmp_path: Path) -> None:
    """A graph with no publishable crates yields one not-applicable check."""
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(
        root, crate_with_registries(root, "skipped", publish=False)
    )

    report, _root, _home = run_check(tmp_path, CheckSetup(workspace=workspace))

    check = single_check(report)
    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.NOT_APPLICABLE,
        CredentialSourceKind.NONE,
    ), "an empty plan must report not-applicable with no source"
    assert report.registry_restrictions_inspected is True, (
        "an empty plan must still record that restrictions were inspected"
    )


def test_without_a_graph_only_the_default_registry_is_checked(tmp_path: Path) -> None:
    """No graph means per-crate restrictions were not inspected."""
    report, _root, _home = run_check(tmp_path, CheckSetup())

    assert single_check(report).registry == CRATES_IO_REGISTRY, (
        "without a graph the default registry must be checked"
    )
    assert report.registry_restrictions_inspected is False, (
        "without a graph the restrictions must be reported uninspected"
    )


def test_missing_credentials_error_names_sources_and_cargo_home(
    tmp_path: Path,
) -> None:
    """The raised message names the registry, sources, Cargo home, and remediation."""
    root = tmp_path / "workspace"
    root.mkdir()
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()

    with pytest.raises(PublishCredentialsError) as excinfo:
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=make_workspace(root, crate_with_registries(root, "alpha")),
            options=CredentialCheckOptions(environ={"CARGO_HOME": str(cargo_home)}),
        )

    message = str(excinfo.value)
    expected_fragments = (
        "No Cargo registry credentials are available for: crates-io.",
        "environment variable CARGO_REGISTRY_TOKEN: absent",
        f"credentials file {cargo_home / 'credentials.toml'}: absent",
        f"Effective CARGO_HOME: {cargo_home}",
        "cargo login --registry crates-io",
        "CARGO_REGISTRY_TOKEN",
        "credentials.toml",
    )
    missing = [fragment for fragment in expected_fragments if fragment not in message]
    assert not missing, f"the error message must name {missing!r}; got:\n{message}"


def test_missing_credentials_for_named_registry_names_its_login_flag(
    tmp_path: Path,
) -> None:
    """A named registry's remediation uses --registry and its own variable."""
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(
        root, crate_with_registries(root, "alpha", registries=("internal",))
    )

    with pytest.raises(PublishCredentialsError) as excinfo:
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=workspace,
            options=CredentialCheckOptions(
                environ={"CARGO_HOME": str(tmp_path / "cargo-home")}
            ),
        )

    message = str(excinfo.value)
    assert "cargo login --registry internal" in message, (
        "a named registry remediation must pass --registry"
    )
    assert "CARGO_REGISTRIES_INTERNAL_TOKEN" in message, (
        "a named registry remediation must name its token variable"
    )


def test_remediation_uses_the_legacy_credentials_path(tmp_path: Path) -> None:
    """A legacy credentials file is named in the remediation, not .toml."""
    root = tmp_path / "workspace"
    root.mkdir()
    cargo_home = tmp_path / "cargo-home"
    write_credentials(cargo_home, "[registry]\n", legacy=True)

    with pytest.raises(PublishCredentialsError) as excinfo:
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=make_workspace(root, crate_with_registries(root, "alpha")),
            options=CredentialCheckOptions(environ={"CARGO_HOME": str(cargo_home)}),
        )

    message = str(excinfo.value)
    assert f"credentials file {cargo_home / 'credentials'}: absent" in message, (
        "the selected legacy credentials path must be reported"
    )
    assert f"add a token to {cargo_home / 'credentials'}." in message, (
        "the remediation must name the file Cargo actually reads"
    )


def test_missing_error_keeps_failing_crate_evidence_and_names_it(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A merged missing result reports the failing crate, not a sibling's token.

    When alpha holds a token and beta does not, the registry is missing for
    beta. Listing alpha's token under a "no credentials" error, and leaving
    beta unnamed, would send an operator to the wrong crate.
    """
    root = tmp_path / "workspace"
    root.mkdir()
    alpha = crate_with_registries(root, "alpha", registries=("internal",))
    beta = crate_with_registries(root, "beta", registries=("internal",))
    alpha_config = write_workspace_config(
        alpha.root_path, '[registries.internal]\ntoken = "alpha-token"\n'
    )
    workspace = make_workspace(root, alpha, beta)

    with caplog.at_level("INFO"), pytest.raises(PublishCredentialsError) as excinfo:
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=workspace,
            options=CredentialCheckOptions(
                environ={"CARGO_HOME": str(tmp_path / "cargo-home")}
            ),
        )

    message = str(excinfo.value)
    expected_fragments = (
        "No Cargo registry credentials are available for: internal.",
        "Registry internal (crate beta):",
    )
    missing = [fragment for fragment in expected_fragments if fragment not in message]
    assert not missing, f"the error must name {missing!r}; got:\n{message}"
    assert "alpha-token" not in message, "a token value must never reach the error"
    assert str(alpha_config) not in message, (
        "a sibling crate's winning config must not appear in the missing error"
    )
    assert not any(line.endswith(": found") for line in message.splitlines()), (
        "a missing error must not list a found source"
    )
    assert "Credentials were found for: alpha" in message, (
        "a sibling crate's success must be reported separately"
    )
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert "found for alpha in configuration" in rendered, (
        "the sibling log must name the crate and the source it used"
    )


def test_registry_and_check_share_one_configuration_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The target registry and the credential check come from one Cargo view.

    Two reads could disagree if the configuration changed between them, which
    would reject a run for a registry the crate no longer targets.
    """
    reads: list[Path] = []
    real_discover = publish_cargo_config.discover_cargo_configuration

    def _counting_discover(
        workspace_root: Path,
        cargo_home: Path,
        *,
        options: publish_cargo_files.ConfigurationSearch | None = None,
    ) -> publish_cargo_config.CargoConfiguration:
        """Count one configuration discovery per call."""
        reads.append(tmp_path)
        return real_discover(workspace_root, cargo_home, options=options)

    monkeypatch.setattr(
        publish_cargo_config, "discover_cargo_configuration", _counting_discover
    )
    root = tmp_path / "workspace"
    workspace = make_workspace(root, crate_with_registries(root, "alpha"))

    check_publish_credentials(
        workspace_root=root,
        configuration=make_config(),
        workspace=workspace,
        options=CredentialCheckOptions(
            environ={"CARGO_HOME": str(tmp_path / "cargo-home")}
        ),
    )

    assert len(reads) == 1, "one crate must read the Cargo configuration once"
