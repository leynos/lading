"""Token-egress tests for the live publish credential check."""

import collections.abc as cabc
import logging
from pathlib import Path

import pytest

from lading.commands.publish_cargo_config import CRATES_IO_REGISTRY
from lading.commands.publish_credential_report import emit_report
from lading.commands.publish_credentials import (
    CredentialCheckOptions,
    CredentialCheckOutcome,
    CredentialSourceState,
    check_publish_credentials,
    ensure_publish_credentials,
)
from lading.commands.publish_errors import PublishCredentialsError
from lading.utils import metrics

from .conftest import make_config, make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    write_credentials,
    write_workspace_config,
)


@pytest.fixture(autouse=True)
def _reset_metrics() -> cabc.Iterator[None]:
    """Isolate the metric registry for each test."""
    metrics.reset()
    yield
    metrics.reset()


def test_successful_check_never_logs_the_token(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A found token is logged by source, never by value."""
    sentinel = "sentinel-token-value-376"
    root = tmp_path / "workspace"
    root.mkdir()
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()

    with caplog.at_level(
        logging.INFO, logger="lading.commands.publish_credential_report"
    ):
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=make_workspace(root, crate_with_registries(root, "alpha")),
            options=CredentialCheckOptions(
                environ={
                    "CARGO_HOME": str(cargo_home),
                    "CARGO_REGISTRY_TOKEN": sentinel,
                }
            ),
        )

    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert "Registry credentials for crates-io: found in environment variable" in (
        rendered
    ), "the successful check must log the source without the token"
    assert sentinel not in rendered, "the token value must never be logged"


def test_relative_cargo_home_without_a_token_is_indeterminate(
    tmp_path: Path,
) -> None:
    """A relative CARGO_HOME's staged contents cannot be proved absent."""
    report, _root, _home = run_check(
        tmp_path, CheckSetup(environ={"CARGO_HOME": "relative-cargo-home"})
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "a relative CARGO_HOME must not produce a definitive missing result"
    )
    assert any(
        source.state is CredentialSourceState.UNVERIFIED
        for source in check.checked_sources
    ), "the unverified relative home must be recorded"


def test_unreadable_configuration_path_is_indeterminate(tmp_path: Path) -> None:
    """A configuration path whose status cannot be read is not treated as absent."""
    root = tmp_path / "workspace"
    cargo_dir = root / ".cargo"
    cargo_dir.mkdir(parents=True)
    (cargo_dir / "config").symlink_to(cargo_dir / "config")

    report, _root, _home = run_check(tmp_path, CheckSetup())

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.INDETERMINATE, (
        "an unreadable configuration path must make the result indeterminate"
    )


@pytest.mark.parametrize(
    "setup",
    [
        pytest.param(
            CheckSetup(environ={"CARGO_REGISTRY_TOKEN": "sentinel-token-376"}),
            id="environment",
        ),
        pytest.param(
            CheckSetup(credentials='[registry]\ntoken = "sentinel-token-376"\n'),
            id="credentials-file",
        ),
        pytest.param(
            CheckSetup(config='[registry]\ntoken = "sentinel-token-376"\n'),
            id="configuration",
        ),
    ],
)
def test_found_token_never_escapes_the_resolver(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    setup: CheckSetup,
) -> None:
    """A token found in any source stays out of fields, logs, and metrics."""
    sentinel = "sentinel-token-376"

    report, _root, _home = run_check(tmp_path, setup)
    check = single_check(report)
    assert check.outcome is CredentialCheckOutcome.FOUND, (
        "the sentinel must first reach the parser for the leak check to be meaningful"
    )

    with caplog.at_level(
        logging.INFO, logger="lading.commands.publish_credential_report"
    ):
        emit_report(report)

    rendered_log = "\n".join(record.getMessage() for record in caplog.records)
    leaked = [
        where
        for where, rendered in (
            ("report", repr(report)),
            ("log", rendered_log),
            ("metrics", repr(metrics.snapshot())),
        )
        if sentinel in rendered
    ]
    assert not leaked, f"the token leaked into {leaked}"


@pytest.mark.parametrize(
    "source",
    ["environment", "credentials-file", "configuration"],
)
def test_found_token_is_absent_from_a_missing_registry_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, source: str
) -> None:
    """A found token never reaches the exception for another missing registry."""
    sentinel = "sentinel-token-376"
    root = tmp_path / "workspace"
    root.mkdir()
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()
    environ = {"CARGO_HOME": str(cargo_home)}
    match source:
        case "environment":
            environ["CARGO_REGISTRY_TOKEN"] = sentinel
        case "credentials-file":
            write_credentials(cargo_home, f'[registry]\ntoken = "{sentinel}"\n')
        case _:
            write_workspace_config(root, f'[registry]\ntoken = "{sentinel}"\n')
    alpha = crate_with_registries(root, "alpha")
    beta = crate_with_registries(root, "beta", registries=("internal",))
    workspace = make_workspace(root, alpha, beta)
    options = CredentialCheckOptions(environ=environ)

    report = check_publish_credentials(
        workspace_root=root,
        configuration=make_config(),
        workspace=workspace,
        options=options,
    )
    crates_io = next(
        check for check in report.checks if check.registry == CRATES_IO_REGISTRY
    )
    assert crates_io.outcome is CredentialCheckOutcome.FOUND, (
        "the sentinel must be found before the egress assertion is meaningful"
    )

    with (
        caplog.at_level(
            logging.INFO, logger="lading.commands.publish_credential_report"
        ),
        pytest.raises(PublishCredentialsError) as excinfo,
    ):
        ensure_publish_credentials(
            workspace_root=root,
            configuration=make_config(),
            workspace=workspace,
            options=options,
        )

    message = str(excinfo.value)
    rendered_log = "\n".join(record.getMessage() for record in caplog.records)
    assert "available for: internal" in message, (
        "the error must name the registry with no credentials"
    )
    leaked = [
        where
        for where, rendered in (
            ("error", message),
            ("log", rendered_log),
            ("metrics", repr(metrics.snapshot())),
        )
        if sentinel in rendered
    ]
    assert not leaked, f"the token leaked into {leaked}"
