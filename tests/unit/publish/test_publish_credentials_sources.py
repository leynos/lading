"""Tests for the token sources a live publish credential check reads."""

import collections.abc as cabc
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lading.commands.publish_cargo_config import (
    CRATES_IO_REGISTRY,
    registry_provider_variable,
    registry_token_variable,
)
from lading.commands.publish_credentials import (
    CredentialCheckOutcome,
    CredentialSourceKind,
    CredentialSourceState,
)
from lading.utils import metrics

from .conftest import make_config, make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    source_states,
    write_credentials,
    write_workspace_config,
)


@pytest.fixture(autouse=True)
def _reset_metrics() -> cabc.Iterator[None]:
    """Isolate the metric registry for each test."""
    metrics.reset()
    yield
    metrics.reset()


_NO_CREDENTIALS = (
    CredentialCheckOutcome.MISSING,
    CredentialSourceKind.NONE,
)


def test_missing_credentials_report_every_checked_source(tmp_path: Path) -> None:
    """A missing token records the environment, file, and configuration checks."""
    report, _root, cargo_home = run_check(tmp_path, CheckSetup())

    check = single_check(report)
    states = source_states(check)
    assert (check.outcome, check.source) == _NO_CREDENTIALS, (
        "a workspace with no credentials must report the missing outcome"
    )
    assert check.cargo_home == cargo_home, (
        "the check must record the effective Cargo home"
    )
    assert states["environment variable CARGO_REGISTRY_TOKEN"] is (
        CredentialSourceState.ABSENT
    ), "the token environment variable must be reported absent"
    assert any(
        identifier.startswith("credentials file ")
        and state is CredentialSourceState.ABSENT
        for identifier, state in states.items()
    ), "the credentials file must be reported as absent"
    assert states["Cargo configuration files"] is CredentialSourceState.ABSENT, (
        "the configuration check must be reported absent when no file exists"
    )


def test_environment_token_is_found_first(tmp_path: Path) -> None:
    """A token in CARGO_REGISTRY_TOKEN is found without reading a file."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            credentials='[registry]\ntoken = "from-file"\n',
            environ={"CARGO_REGISTRY_TOKEN": "from-environment"},
        ),
    )

    check = single_check(report)
    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.ENVIRONMENT,
    ), "an environment token must win with the environment source"


def test_legacy_credentials_file_wins_over_toml(tmp_path: Path) -> None:
    """When both spellings exist, the extensionless credentials file is read.

    The ``.toml`` file is deliberately malformed: if Cargo (and the resolver)
    read it, the outcome would be indeterminate rather than found.
    """
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()
    write_credentials(cargo_home, "[registry\nnot toml", legacy=False)
    write_credentials(cargo_home, '[registry]\ntoken = "from-legacy"\n', legacy=True)

    report, _root, _home = run_check(tmp_path, CheckSetup())

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CREDENTIALS_FILE,
    ), "the legacy credentials file must supply the token"
    assert any(
        source.identifier == f"credentials file {cargo_home / 'credentials'}"
        and source.state is CredentialSourceState.FOUND
        for source in check.checked_sources
    ), "the legacy credentials file must be the recorded source"


def test_credentials_toml_is_read_when_legacy_is_absent(tmp_path: Path) -> None:
    """The .toml credentials file is read when the legacy name does not exist."""
    report, _root, cargo_home = run_check(
        tmp_path, CheckSetup(credentials='[registry]\ntoken = "from-toml"\n')
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CREDENTIALS_FILE,
    ), "the .toml credentials file must be read when the legacy name is absent"
    assert any(
        source.identifier == f"credentials file {cargo_home / 'credentials.toml'}"
        and source.state is CredentialSourceState.FOUND
        for source in check.checked_sources
    ), "the .toml credentials file must be the recorded source"


def test_legacy_top_level_token_is_read_as_the_crates_io_token(
    tmp_path: Path,
) -> None:
    """Cargo's legacy top-level credentials token counts for crates.io."""
    report, _root, _home = run_check(
        tmp_path, CheckSetup(credentials='token = "legacy-top-level"\n')
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CREDENTIALS_FILE,
    ), "a top-level credentials token must count as the crates.io token"


def test_configuration_token_is_found_after_the_credentials_file(
    tmp_path: Path,
) -> None:
    """A registry token in Cargo configuration is a valid source."""
    report, root, _home = run_check(
        tmp_path, CheckSetup(config='[registry]\ntoken = "from-config"\n')
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "a configuration token must be reported with the configuration source"
    assert any(
        source.identifier == f"Cargo configuration file {root / '.cargo' / 'config'}"
        and source.state is CredentialSourceState.FOUND
        for source in check.checked_sources
    ), "the configuration file must be the recorded source"


def test_legacy_configuration_wins_over_toml(tmp_path: Path) -> None:
    """When both config spellings exist, the extensionless file is read."""
    root = tmp_path / "workspace"
    root.mkdir()
    write_workspace_config(root, "[registry\nnot toml", legacy=False)
    write_workspace_config(root, '[registry]\ntoken = "from-legacy-config"\n')

    report, _root, _cargo_home = run_check(tmp_path, CheckSetup())

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "the legacy configuration file must supply the token"


def test_member_crate_configuration_is_discovered(tmp_path: Path) -> None:
    """A publishable member's .cargo/config is read, as Cargo would."""
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha", registries=("internal",))
    write_workspace_config(
        crate.root_path, '[registries.internal]\ntoken = "member-token"\n'
    )
    workspace = make_workspace(root, crate)

    report, _root, _home = run_check(tmp_path, CheckSetup(workspace=workspace))

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "a member crate's configuration must supply its registry token"


def test_extra_staging_root_configuration_is_discovered(tmp_path: Path) -> None:
    """A staging-parent .cargo/config is read, as Cargo would at publish time."""
    staging_parent = tmp_path / "staging-parent"
    write_workspace_config(staging_parent, '[registry]\ntoken = "staging-token"\n')

    report, _root, _home = run_check(
        tmp_path, CheckSetup(staging_parent=staging_parent)
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "a staging-parent configuration must supply the token"


def test_stage_excluded_member_configuration_is_not_read(tmp_path: Path) -> None:
    """A member configuration staging omits cannot supply the token."""
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha", registries=("internal",))
    write_workspace_config(
        crate.root_path, '[registries.internal]\ntoken = "member-token"\n'
    )
    workspace = make_workspace(root, crate)

    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            workspace=workspace,
            configuration=make_config(stage_exclude=("alpha/.cargo",)),
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.MISSING, (
        "a configuration file excluded from staging must not count as a token source"
    )


def test_excluded_legacy_config_falls_through_to_the_toml_spelling(
    tmp_path: Path,
) -> None:
    """An excluded ``config`` must not hide the staged ``config.toml``."""
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha", registries=("internal",))
    write_workspace_config(
        crate.root_path, '[registries.internal]\ntoken = "toml-token"\n', legacy=False
    )
    write_workspace_config(
        crate.root_path, '[registries.internal]\ntoken = "legacy-token"\n'
    )
    workspace = make_workspace(root, crate)

    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            workspace=workspace,
            configuration=make_config(stage_exclude=("alpha/.cargo/config",)),
        ),
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CONFIGURATION,
    ), "the retained .toml spelling must supply the token"
    assert any(
        source.identifier
        == f"Cargo configuration file {crate.root_path / '.cargo' / 'config.toml'}"
        and source.state is CredentialSourceState.FOUND
        for source in check.checked_sources
    ), "the .toml file must be the recorded source"


def test_named_registry_tokens_use_the_normalized_variables(tmp_path: Path) -> None:
    """A named registry reads its own token variable and credentials table."""
    workspace = make_workspace(
        tmp_path / "workspace",
        crate_with_registries(
            tmp_path / "workspace", "internal", registries=("internal.registry",)
        ),
    )

    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            environ={"CARGO_REGISTRIES_INTERNAL_REGISTRY_TOKEN": "named-token"},
            workspace=workspace,
        ),
    )

    check = single_check(report)

    assert check.registry == "internal.registry", (
        "a sole publish registry must become the target registry"
    )
    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.ENVIRONMENT,
    ), "the named registry token must be found in the environment"
    assert (
        "environment variable CARGO_REGISTRIES_INTERNAL_REGISTRY_TOKEN"
        in source_states(check)
    ), "the normalised named-registry variable must be reported"


@given(
    name=st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]*", fullmatch=True).filter(
        lambda value: value != CRATES_IO_REGISTRY
    )
)
def test_named_registry_variable_normalization(name: str) -> None:
    """Registry names map to upper case with dashes and dots as underscores."""
    normalized = name.upper().replace("-", "_").replace(".", "_")

    assert registry_token_variable(name) == (f"CARGO_REGISTRIES_{normalized}_TOKEN"), (
        "the named registry token variable must be normalised"
    )
    assert registry_provider_variable(name) == (
        f"CARGO_REGISTRIES_{normalized}_CREDENTIAL_PROVIDER"
    ), "the named registry provider variable must be normalised"


def test_crates_io_uses_the_special_token_variable() -> None:
    """crates.io keeps its dedicated CARGO_REGISTRY_TOKEN name."""
    assert registry_token_variable(CRATES_IO_REGISTRY) == "CARGO_REGISTRY_TOKEN", (
        "crates.io must use CARGO_REGISTRY_TOKEN"
    )
    assert registry_provider_variable(CRATES_IO_REGISTRY) == (
        "CARGO_REGISTRY_CREDENTIAL_PROVIDER"
    ), "crates.io must use CARGO_REGISTRY_CREDENTIAL_PROVIDER"


def test_malformed_credentials_file_is_indeterminate(tmp_path: Path) -> None:
    """An unparseable credentials file prevents a definitive missing result."""
    report, _root, cargo_home = run_check(
        tmp_path, CheckSetup(credentials="[registry\nnot toml")
    )

    check = single_check(report)
    states = source_states(check)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.INDETERMINATE,
        CredentialSourceKind.CREDENTIALS_FILE,
    ), "a malformed credentials file must make the result indeterminate"
    assert states[f"credentials file {cargo_home / 'credentials.toml'}"] is (
        CredentialSourceState.MALFORMED
    ), "the malformed credentials file must be reported as malformed"


def test_unreadable_credentials_file_is_indeterminate(tmp_path: Path) -> None:
    """A credentials path that cannot be read prevents a definitive result."""
    cargo_home = tmp_path / "cargo-home"
    (cargo_home / "credentials.toml").mkdir(parents=True)

    report, _root, _home = run_check(tmp_path, CheckSetup())

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "an unreadable credentials path must make the result indeterminate"
    )


def test_malformed_configuration_is_indeterminate(tmp_path: Path) -> None:
    """An unparseable Cargo configuration prevents a definitive missing result."""
    report, _root, _home = run_check(tmp_path, CheckSetup(config="[registry\nnot toml"))

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.INDETERMINATE,
        CredentialSourceKind.CONFIGURATION,
    ), "a malformed configuration file must make the result indeterminate"
