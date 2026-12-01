"""Tests for credential resolution inside ``publish.run`` (issue #376)."""

import collections.abc as cabc
import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

import pytest

from lading import workspace as workspace_module
from lading.commands import publish, publish_plan, publish_preflight
from lading.commands.publish_credentials import (
    PUBLISH_CREDENTIALS_CHECK_METRIC,
    CredentialCheckOutcome,
    CredentialSourceKind,
)
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_errors import (
    PublishCredentialsError,
    PublishPreflightError,
)
from lading.utils import metrics

from .conftest import CallTrackingRunner, make_config, make_crate, make_workspace
from .credential_test_helpers import crate_with_registries

if typ.TYPE_CHECKING:
    from lading.config import LadingConfig
    from lading.workspace import WorkspaceGraph
    from tests.helpers.publish_digests import PublishRig


@pytest.fixture(autouse=True)
def _reset_metrics() -> cabc.Iterator[None]:
    """Isolate the metric registry for each test."""
    metrics.reset()
    yield
    metrics.reset()


def _missing_credentials_home(tmp_path: Path) -> Path:
    """Return an empty Cargo home with no credentials or configuration."""
    home = tmp_path / "empty-cargo-home"
    home.mkdir()
    return home


def _credential_series() -> dict[tuple[tuple[str, str], ...], int]:
    """Return the credential-check counter series in the registry."""
    return {
        labels: value
        for (name, labels), value in metrics.snapshot().items()
        if name == PUBLISH_CREDENTIALS_CHECK_METRIC
    }


def _record_preflight_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[object, ...]]:
    """Replace the pre-flight with a recorder that fails if it is invoked."""
    calls: list[tuple[object, ...]] = []

    def _record(*args: object, **_kwargs: object) -> None:
        """Record the unexpected call and fail the test."""
        calls.append(args)
        message = "pre-flight must not run before credentials are resolved"
        raise AssertionError(message)

    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _record)
    return calls


@dc.dataclass(frozen=True, slots=True)
class _LiveRun:
    """The workspace, runner, and staging context for one live publish."""

    root: Path
    workspace: WorkspaceGraph
    runner: CallTrackingRunner
    build_directory: Path
    configuration: LadingConfig | None = None


def _run_live(case: _LiveRun) -> str:
    """Run a live publish with a call-recording runner."""
    return publish.run(
        case.root,
        case.configuration or make_config(),
        case.workspace,
        options=publish.PublishOptions(
            build_directory=case.build_directory,
            command_runner=case.runner,
            live=True,
        ),
    )


def test_live_publish_without_credentials_fails_before_the_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing credentials abort before git, cargo check, or cargo test run."""
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    cargo_home = _missing_credentials_home(tmp_path)
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    preflight_calls = _record_preflight_calls(monkeypatch)
    runner = CallTrackingRunner()

    with pytest.raises(PublishCredentialsError) as excinfo:
        _run_live(_LiveRun(root, workspace, runner, tmp_path / "build"))

    message = str(excinfo.value)
    assert "No Cargo registry credentials are available for: crates-io." in message, (
        "the failure must name the registry and missing outcome"
    )
    assert f"Effective CARGO_HOME: {cargo_home}" in message, (
        "the failure must name the effective Cargo home"
    )
    assert not preflight_calls, "the pre-flight must not start"
    assert not runner.calls, "no git or cargo command may run before the check"


def test_relative_cargo_home_warns_and_does_not_fail_definitively(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A relative CARGO_HOME's staged contents are unknown, so the run continues."""
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    monkeypatch.setenv("CARGO_HOME", "relative-cargo-home")

    with caplog.at_level(
        logging.WARNING, logger="lading.commands.publish_credential_report"
    ):
        message = _run_live(
            _LiveRun(root, workspace, CallTrackingRunner(), tmp_path / "build")
        )

    assert message.startswith(f"Publish plan for {root}"), (
        "a relative CARGO_HOME must not fail the live run definitively"
    )
    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert "CARGO_HOME is a relative path" in rendered, (
        "the relative CARGO_HOME warning must be logged"
    )
    assert "Could not determine registry credentials" in rendered, (
        "the unresolved relative home must be reported as indeterminate"
    )


def test_option_validation_still_precedes_the_credential_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live/allow-unpublished rejection keeps its precedence."""
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    monkeypatch.setenv("CARGO_HOME", str(_missing_credentials_home(tmp_path)))
    _record_preflight_calls(monkeypatch)

    with pytest.raises(PublishPreflightError) as excinfo:
        publish.run(
            root,
            make_config(),
            workspace,
            options=publish.PublishOptions(
                live=True,
                allow_unpublished_workspace_deps=True,
                command_runner=CallTrackingRunner(),
            ),
        )

    assert "Unpublished workspace dependency override is only valid" in str(
        excinfo.value
    ), "option validation must keep its precedence over the credential check"
    assert _credential_series() == {}, "option validation must not count a check"


def test_dry_run_without_credentials_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry run neither resolves credentials nor records a metric series."""
    monkeypatch.setenv("CARGO_HOME", str(_missing_credentials_home(tmp_path)))
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    runner = CallTrackingRunner()

    message = publish.run(
        root,
        make_config(),
        workspace,
        options=publish.PublishOptions(
            build_directory=tmp_path / "build",
            command_runner=runner,
            live=False,
        ),
    )

    assert message.startswith(f"Publish plan for {root}"), (
        "a dry run must still return the publish plan"
    )
    assert _credential_series() == {}, "dry runs must record no credential metric"
    assert len(runner.calls) == 2, "the dry-run package and publish still run"


def test_live_publish_logs_and_counts_the_credential_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A found token is logged by source and labelled in the metric."""
    sentinel = "sentinel-token-value-376"
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()
    (cargo_home / "credentials.toml").write_text(
        f'[registry]\ntoken = "{sentinel}"\n', encoding="utf-8"
    )
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))

    with caplog.at_level(
        logging.INFO, logger="lading.commands.publish_credential_report"
    ):
        _run_live(_LiveRun(root, workspace, CallTrackingRunner(), tmp_path / "build"))

    rendered = "\n".join(record.getMessage() for record in caplog.records)
    assert f"found in credentials file {cargo_home / 'credentials.toml'}" in rendered, (
        "the found token must be logged by source, not value"
    )
    assert sentinel not in rendered, "the token value must never be logged"
    assert _credential_series() == {
        (("outcome", "found"), ("source", "credentials-file")): 1
    }, "one credential check must be counted with closed label values"


def test_live_publish_counts_not_applicable_for_an_empty_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live run with no publishable crates records one not-applicable check."""
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "skipped", publish_flag=False))
    monkeypatch.setenv("CARGO_HOME", str(_missing_credentials_home(tmp_path)))

    _run_live(_LiveRun(root, workspace, CallTrackingRunner(), tmp_path / "build"))

    assert _credential_series() == {
        (("outcome", "not-applicable"), ("source", "none")): 1
    }, "an empty plan records exactly one not-applicable check"


def test_metric_labels_use_only_closed_enum_values(tmp_path: Path) -> None:
    """Every credential metric label value belongs to a closed enumeration."""
    root = tmp_path / "workspace"
    workspace = make_workspace(root, make_crate(root, "alpha"))
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()

    publish.run(
        root,
        make_config(),
        workspace,
        options=publish.PublishOptions(
            build_directory=tmp_path / "build",
            command_runner=CallTrackingRunner(),
            live=True,
        ),
    )

    series = _credential_series()
    assert series, "the live run must record a credential check"
    for labels in series:
        label_map = dict(labels)
        assert set(label_map) == {"outcome", "source"}, (
            "credential metric labels must be outcome and source only"
        )
        assert (
            CredentialCheckOutcome(label_map["outcome"]).value == label_map["outcome"]
        ), "the outcome label must be a closed enumeration value"
        assert CredentialSourceKind(label_map["source"]).value == label_map["source"], (
            "the source label must be a closed enumeration value"
        )


def test_live_publish_without_a_supplied_graph_checks_plan_registries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live run loads the graph so the gate targets the registries it plans."""
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha", registries=("internal",))
    workspace = make_workspace(root, crate)
    monkeypatch.setattr(workspace_module, "load_workspace", lambda _root: workspace)
    monkeypatch.setenv("CARGO_HOME", str(_missing_credentials_home(tmp_path)))

    with pytest.raises(PublishCredentialsError) as excinfo:
        publish.run(
            root,
            make_config(),
            None,
            options=publish.PublishOptions(
                build_directory=tmp_path / "build",
                command_runner=CallTrackingRunner(),
                live=True,
            ),
        )

    assert "No Cargo registry credentials are available for: internal." in str(
        excinfo.value
    ), "the gate must check the registry the loaded plan publishes to"


def test_live_run_rediscovers_the_workspace_after_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Planning reads manifests as pre-flight left them, not as the gate saw them.

    The live gate loads the graph to choose target registries. Pre-flight
    ``aux_build`` commands may then add members or change dependency edges, so
    reusing the gate's graph would plan from stale membership.
    """
    root = tmp_path / "workspace"
    root.mkdir()
    crate = crate_with_registries(root, "alpha")
    gate_workspace = make_workspace(root, crate)
    fresh_workspace = make_workspace(root, crate)
    loaded: list[Path] = []

    def _load_fresh(workspace_root: Path) -> WorkspaceGraph:
        """Return a different graph for each discovery and record the root."""
        loaded.append(workspace_root)
        if len(loaded) > 2:
            message = "more than two discoveries ran"
            raise AssertionError(message)
        return gate_workspace if len(loaded) == 1 else fresh_workspace

    monkeypatch.setattr(workspace_module, "load_workspace", _load_fresh)
    captured: list[WorkspaceGraph] = []

    def _capture_plan(
        workspace: WorkspaceGraph,
        _configuration: LadingConfig,
        *,
        workspace_root: Path,
    ) -> object:
        """Record the graph planning received, then stop the run."""
        captured.append(workspace)
        message = "stop after planning"
        raise PublishPreflightError(message)

    monkeypatch.setattr(publish_plan, "plan_publication", _capture_plan)

    with pytest.raises(PublishPreflightError):
        publish.run(
            root,
            make_config(),
            None,
            options=publish.PublishOptions(
                build_directory=tmp_path / "build",
                command_runner=CallTrackingRunner(),
                live=True,
            ),
        )

    assert loaded == [root, root], (
        "the gate must load the graph, and planning must discover it again"
    )
    assert captured[0] is fresh_workspace, (
        "planning must use the graph discovered after pre-flight"
    )
    assert gate_workspace is not fresh_workspace, (
        "the probe needs two distinct graph objects to tell them apart"
    )


def test_checked_live_gate_reuses_the_initial_graph(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checked live run discovers once before pre-flight and once afterwards."""
    graph = digest_rig.workspace()
    discovered: list[Path] = []

    def load_graph(
        root: Path, *, locked: bool, redact: cabc.Callable[[str], str]
    ) -> WorkspaceGraph:
        """Record each locked discovery without dispatching real Cargo."""
        assert locked, "a checked plan always discovers from a locked workspace"
        assert redact("example") == "example", "preserve ordinary metadata text"
        discovered.append(root)
        return graph

    monkeypatch.setattr(workspace_module, "load_workspace", load_graph)
    monkeypatch.setenv("CARGO_REGISTRY_TOKEN", "fixture-registry-credential")
    publish.run(
        digest_rig.root,
        make_config(),
        options=publish.PublishOptions(
            live=True,
            build_directory=digest_rig.build_directory,
            command_runner=digest_rig.cargo,
            published_digest_fetcher=digest_rig.registry,
            expect_digests=digest_rig.digests_file(),
            cargo_environment=CargoEnvironment(None, digest_rig.build_directory),
        ),
    )
    assert discovered == [digest_rig.root, digest_rig.root], (
        "initial digest validation and the credential gate share one graph"
    )
