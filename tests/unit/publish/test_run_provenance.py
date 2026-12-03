"""Tests for release-provenance wiring inside ``publish.run``."""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import (
    publish,
    publish_digest_report,
    publish_pipeline,
    publish_plan,
    publish_planning,
    publish_preflight,
    publish_provenance,
    publish_staging,
)
from lading.commands.publish_errors import PublishProvenanceError
from lading.commands.publish_skip import (
    SkipPreflightDecision,
    SkipPreflightSource,
)

from .conftest import make_config, make_workspace

if typ.TYPE_CHECKING:
    from lading.commands.publish_provenance_repository import (
        CargoReleaseProvenanceRepository,
    )
    from lading.runtime import CaptureControls, CommandRunner

MISSING_TAG_MESSAGE = "Release provenance check failed: the release tag is missing"
HEAD_MOVED_MESSAGE = "Release provenance check failed: HEAD moved during the pre-flight"
VERIFIED_HEAD = "1" * 40
RELEASE_VERSION = "0.1.0"
# A live run discovers the workspace once for the credential gate and again
# after the pre-flight; only the second graph is planned from.
_LIVE_ORDER = (
    "load-workspace",
    "credentials",
    "provenance",
    "preflight",
    "load-workspace",
    "crate-versions",
    "plan",
    "head-stable",
    "stage",
    "dispatch",
)
_LIVE_UNGUARDED_ORDER = (
    "load-workspace",
    "credentials",
    "preflight",
    "load-workspace",
    "plan",
    "stage",
    "dispatch",
)
_DRY_RUN_ORDER = ("preflight", "load-workspace", "plan", "stage", "dispatch")


@dc.dataclass(frozen=True, slots=True)
class _StagedWorkspace:
    """Minimal stand-in for the staged-workspace handle."""

    staging_root: Path
    preparation: object
    retained: bool = False


@dc.dataclass(slots=True)
class _StageContext:
    """Shared state and switches for the stubbed publish stages.

    Each method replaces one collaborator of ``publish.run``; the methods record
    their stage in :attr:`events` so a test can assert the execution order, and
    the two flags make the provenance stages refuse on demand.
    """

    root: Path
    fail_provenance: bool = False
    fail_head_check: bool = False
    events: list[str] = dc.field(default_factory=list)
    confirmed_heads: list[str] = dc.field(default_factory=list)
    checked_versions: list[str] = dc.field(default_factory=list)
    discovered_graph: object = None
    planned_graphs: list[object] = dc.field(default_factory=list)
    crate_check_graphs: list[object] = dc.field(default_factory=list)

    def discover_workspace(self) -> object:
        """Record the workspace discovery and return a fresh stub graph."""
        self.events.append("load-workspace")
        graph = make_workspace(self.root)
        self.discovered_graph = graph
        return graph

    def verify(self, *_args: object, **_kwargs: object) -> object:
        """Record the provenance check and optionally refuse the release."""
        self.events.append("provenance")
        if self.fail_provenance:
            raise PublishProvenanceError(MISSING_TAG_MESSAGE)
        return publish_provenance.VerifiedRelease(
            version=RELEASE_VERSION, tag="v0.1.0", head_oid=VERIFIED_HEAD
        )

    def confirm(
        self, _repository: object, verified_head_oid: str, **_kwargs: object
    ) -> None:
        """Record the post-preflight HEAD guard and optionally refuse."""
        self.confirmed_heads.append(verified_head_oid)
        self.events.append("head-stable")
        if self.fail_head_check:
            raise PublishProvenanceError(HEAD_MOVED_MESSAGE)

    def crate_versions(
        self, workspace: object, _configuration: object, version: str
    ) -> None:
        """Record the graph and release version the crate check receives."""
        self.crate_check_graphs.append(workspace)
        self.checked_versions.append(version)
        self.events.append("crate-versions")

    def credentials(self, *_args: object, **_kwargs: object) -> None:
        """Record the live credential gate."""
        self.events.append("credentials")

    def preflight(self, *_args: object, **_kwargs: object) -> None:
        """Record the pre-flight."""
        self.events.append("preflight")

    def plan(
        self, workspace: object, *_args: object, **_kwargs: object
    ) -> publish_plan.PublishPlan:
        """Record the graph planning receives and return an empty plan."""
        self.planned_graphs.append(workspace)
        self.events.append("plan")
        return publish_plan.PublishPlan(
            workspace_root=self.root,
            publishable=(),
            skipped_manifest=(),
            skipped_configuration=(),
        )

    @contextlib.contextmanager
    def staged_workspace(
        self, _plan: object, *, options: object, stage_exclude: object = None
    ) -> cabc.Generator[_StagedWorkspace]:
        """Record staging entry and yield a minimal staged workspace."""
        del options, stage_exclude
        self.events.append("stage")
        yield _StagedWorkspace(staging_root=self.root, preparation=object())

    def noop(self, *_args: object, **_kwargs: object) -> None:
        """Replace a stage whose behaviour a test does not observe."""

    def dispatch(self, *_args: object, **_kwargs: object) -> None:
        """Record publication dispatch."""
        self.events.append("dispatch")

    def formatted_plan(self, *_args: object, **_kwargs: object) -> str:
        """Return a canned plan rendering."""
        return "plan"

    def preparation_summary(self, *_args: object, **_kwargs: object) -> list[str]:
        """Return a canned staging summary."""
        return []


def _install_stages(monkeypatch: pytest.MonkeyPatch, context: _StageContext) -> None:
    """Replace every publish stage and the workspace loader with ``context``."""
    replacements: dict[tuple[object, str], object] = {
        (
            publish_planning.PublicationPlanning,
            "discover_workspace",
        ): context.discover_workspace,
        (publish, "_run_live_credential_gate"): context.credentials,
        (publish_provenance, "verify_release_provenance"): context.verify,
        (publish_provenance, "confirm_verified_head"): context.confirm,
        (publish_provenance, "verify_crate_versions"): context.crate_versions,
        (publish_preflight, "_run_preflight_checks"): context.preflight,
        (publish_planning.PublicationPlanning, "plan_from"): context.plan,
        (publish_staging, "staged_workspace"): context.staged_workspace,
        (publish, "_apply_strip_patch_strategy"): context.noop,
        (publish_pipeline, "_dispatch_publication"): context.dispatch,
        (publish, "format_plan"): context.formatted_plan,
        (
            publish_digest_report,
            "format_preparation_summary",
        ): context.preparation_summary,
    }
    for (module, name), replacement in replacements.items():
        monkeypatch.setattr(module, name, replacement)


def _provenance_config(*, require_tag: bool) -> config_module.LadingConfig:
    """Return a configuration with the supplied provenance setting."""
    base = make_config()
    return dc.replace(
        base,
        publish=dc.replace(
            base.publish,
            provenance=config_module.ProvenanceConfig(require_tag=require_tag),
        ),
    )


def test_live_publish_verifies_provenance_before_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An enabled live check proves provenance before any pre-flight work."""
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=True),
        options=publish.PublishOptions(live=True),
    )

    assert tuple(context.events) == _LIVE_ORDER, (
        "tag checks must run before the pre-flight and the workspace load after it"
    )
    assert context.confirmed_heads == [VERIFIED_HEAD], (
        "the guard must compare against the commit the check verified"
    )
    assert context.checked_versions == [RELEASE_VERSION], (
        "the crate check must use the verified release version"
    )


def test_live_publish_loads_the_workspace_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The graph is discovered after the pre-flight and reused for planning."""
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=True),
        options=publish.PublishOptions(live=True),
    )

    after_preflight = context.events[context.events.index("preflight") :]
    assert after_preflight.count("load-workspace") == 1, (
        "the graph must be loaded once after the pre-flight and reused for planning"
    )
    assert len(context.planned_graphs) == 1, "planning must run exactly once"
    assert context.planned_graphs[0] is context.discovered_graph, (
        "planning must receive the very graph discovery returned"
    )
    assert len(context.crate_check_graphs) == 1, "the crate check must run exactly once"
    assert context.crate_check_graphs[0] is context.discovered_graph, (
        "the crate check must receive the same graph instance discovery returned"
    )


@pytest.mark.parametrize(
    "skip_preflight",
    [
        None,
        SkipPreflightDecision(skip=True, source=SkipPreflightSource.COMMAND_LINE),
    ],
    ids=["preflight-enabled", "preflight-skipped"],
)
def test_provenance_failure_stops_the_publish_before_preflight(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skip_preflight: SkipPreflightDecision | None,
) -> None:
    """A refused release aborts before pre-flight, staging, and dispatch."""
    context = _StageContext(root=tmp_path, fail_provenance=True)
    _install_stages(monkeypatch, context)

    with pytest.raises(PublishProvenanceError, match="release tag is missing"):
        publish.run(
            tmp_path,
            _provenance_config(require_tag=True),
            options=publish.PublishOptions(live=True, skip_preflight=skip_preflight),
        )

    assert context.events == ["load-workspace", "credentials", "provenance"], (
        "a refused release must stop before pre-flight, staging and dispatch"
    )


def test_provenance_discovers_a_graph_despite_a_supplied_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller-supplied graph predates the pre-flight, so it is not reused."""
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)
    supplied = make_workspace(tmp_path)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=True),
        supplied,
        options=publish.PublishOptions(live=True),
    )

    assert context.events.count("load-workspace") == 1, (
        "the supplied graph serves the credential gate, so discovery runs once"
    )
    assert context.events.index("load-workspace") > context.events.index("preflight"), (
        "the provenance path must discover the graph after the pre-flight"
    )
    assert context.planned_graphs[0] is context.discovered_graph, (
        "planning must use the discovered graph, not the caller-supplied one"
    )
    assert context.planned_graphs[0] is not supplied, (
        "the caller-supplied graph predates the pre-flight and must be discarded"
    )
    assert context.crate_check_graphs[0] is context.discovered_graph, (
        "the crate check must use the same discovered graph"
    )


@pytest.mark.parametrize(
    ("require_tag", "is_injected_runner_expected"),
    [(True, True), (False, False)],
    ids=["provenance-ran", "provenance-off"],
)
def test_post_preflight_discovery_uses_the_injected_runner_only_for_provenance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    require_tag: bool,
    is_injected_runner_expected: bool,
) -> None:
    """Provenance routes ``cargo metadata`` through the injected runner.

    Without provenance the discovery runner is whatever the run already had,
    so a publish that does not ask for the check behaves as it did before.
    """
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)
    runners: list[object] = []

    def _discover(planning: publish_planning.PublicationPlanning) -> object:
        """Record the runner each discovery was bound to."""
        runners.append(planning.runner)
        return context.discover_workspace()

    monkeypatch.setattr(
        publish_planning.PublicationPlanning, "discover_workspace", _discover
    )

    def _injected(*_args: object, **_kwargs: object) -> tuple[int, str, str]:
        """Stand in for a caller-supplied command runner."""
        return 0, "", ""

    publish.run(
        tmp_path,
        _provenance_config(require_tag=require_tag),
        options=publish.PublishOptions(
            live=True, command_runner=typ.cast("CommandRunner", _injected)
        ),
    )

    assert len(runners) == 2, "a live run discovers for the gate and after pre-flight"
    assert runners[0] is None, "the credential gate keeps the ambient runner"
    assert (runners[1] is _injected) is is_injected_runner_expected, (
        "only a provenance run may bind the injected runner to discovery"
    )


def test_moved_head_is_refused_after_the_preflight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pre-flight that moved HEAD stops the publish before planning."""
    context = _StageContext(root=tmp_path, fail_head_check=True)
    _install_stages(monkeypatch, context)

    with pytest.raises(PublishProvenanceError, match="HEAD moved"):
        publish.run(
            tmp_path,
            _provenance_config(require_tag=True),
            options=publish.PublishOptions(live=True),
        )

    assert context.events == [
        "load-workspace",
        "credentials",
        "provenance",
        "preflight",
        "load-workspace",
        "crate-versions",
        "plan",
        "head-stable",
    ], "a moved HEAD must stop the publish before staging"


def test_dry_run_reports_an_enabled_check_as_not_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A dry run never contacts a remote and publishes as it did before."""
    caplog.set_level(logging.INFO, logger="lading.commands.publish")
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(tmp_path, _provenance_config(require_tag=True))

    assert "provenance" not in context.events, "a dry run must not verify provenance"
    assert tuple(context.events) == _DRY_RUN_ORDER, (
        "a dry run must publish exactly as before"
    )
    assert any(
        "a dry run publishes nothing, so it was not run" in message
        for message in caplog.messages
    ), "the log must explain why an enabled check did not run"


def test_disabled_check_leaves_the_pipeline_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without the flag or the setting nothing about publish changes."""
    caplog.set_level(logging.INFO, logger="lading.commands.publish")
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=False),
        options=publish.PublishOptions(live=True),
    )

    assert tuple(context.events) == _LIVE_UNGUARDED_ORDER, (
        "a disabled check must leave the pipeline unchanged"
    )
    assert not any("provenance" in message.lower() for message in caplog.messages), (
        "a disabled check must log nothing about provenance"
    )


def test_flag_enables_the_check_without_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--require-tag`` overrides a disabled setting."""
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=False),
        options=publish.PublishOptions(live=True, require_tag=True),
    )

    assert "provenance" in context.events, "the flag must enable the check"


def test_flag_disables_the_check_configured_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--no-require-tag`` overrides an enabled setting."""
    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)

    publish.run(
        tmp_path,
        _provenance_config(require_tag=True),
        options=publish.PublishOptions(live=True, require_tag=False),
    )

    assert "provenance" not in context.events, "the negative flag must disable it"


@pytest.mark.parametrize(
    "injected",
    [True, False],
    ids=["injected-runner", "default-runner"],
)
def test_the_provenance_adapter_does_not_borrow_the_pipeline_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, injected: bool
) -> None:
    """Provenance binds its own runner so a Git failure keeps its own error.

    The publish pipeline's default runner maps ``CommandTimeoutError`` onto
    ``PublishPreflightError``. Provenance must not borrow that runner, or a
    timed-out probe would arrive wearing the wrong error and its diagnostic
    would be lost.
    """
    from lading.runtime import CommandTimeoutError, subprocess_runner

    def _timed_out(
        _command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Stand in for a Git probe that never returns within its deadline."""
        del cwd, env, controls
        message = "the probe exceeded its deadline"
        raise CommandTimeoutError(message, 60.0)

    context = _StageContext(root=tmp_path)
    _install_stages(monkeypatch, context)
    captured: list[CargoReleaseProvenanceRepository] = []

    def _capture_repository(
        _root: Path,
        _configuration: object,
        *,
        version_source: object,
        repository: object,
    ) -> publish_provenance.VerifiedRelease:
        """Record the adapter the stage built, then report a verified release."""
        assert version_source is not None, (
            "the stage must bind a release-version source"
        )
        captured.append(typ.cast("CargoReleaseProvenanceRepository", repository))
        return publish_provenance.VerifiedRelease(
            version=RELEASE_VERSION, tag="v0.1.0", head_oid=VERIFIED_HEAD
        )

    monkeypatch.setattr(
        publish_provenance, "verify_release_provenance", _capture_repository
    )
    runner: CommandRunner | None = (
        typ.cast("CommandRunner", _timed_out) if injected else None
    )

    publish.run(
        tmp_path,
        _provenance_config(require_tag=True),
        options=publish.PublishOptions(live=True, command_runner=runner),
    )

    assert len(captured) == 1, "the live check must build exactly one adapter"
    adapter = captured[0]
    expected = _timed_out if injected else subprocess_runner
    assert adapter.runner is expected, (
        "provenance must bind the injected runner, or the subprocess runner "
        "when none was injected, never the pipeline's mapping wrapper"
    )
    if injected:
        with pytest.raises(
            publish_provenance.GitOperationalError, match="Git failed to resolve"
        ):
            adapter.head_commit()
