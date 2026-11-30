"""Run-level tests for publish outcome reporting on failure and interruption."""

import collections.abc as cabc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_pipeline, publish_preflight
from lading.commands.publish_errors import PublishError, PublishPreflightError
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_outcome_report import (
    PLAN_UNAVAILABLE_MESSAGE,
    PUBLISH_CRATE_METRIC,
    PublishOutcomeFinalizer,
)
from lading.commands.publish_outcomes import PublishLedger
from lading.utils import metrics

from .conftest import (
    CallTrackingRunner,
    make_config,
    make_crate,
    make_dependency_chain,
    make_workspace,
)
from .publish_outcome_run_helpers import (
    HEADER_LIVE_PARTIAL,
    CargoScript,
    RunOptions,
    assert_counter,
    cargo_runner,
    run_publish,
    summary_messages,
)

if typ.TYPE_CHECKING:
    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate, WorkspaceGraph


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def test_raising_runner_records_failed_with_its_message(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A pre-spawn failure is attributed to the crate being attempted."""
    caplog.set_level(logging.INFO)

    with pytest.raises(PublishPreflightError):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(raise_preflight=frozenset({"alpha"}))),
            live=True,
        )

    assert any(
        message.startswith("Failed (1): alpha@0.1.0 (registry unknown): ")
        and "cargo could not be spawned" in message
        for message in caplog.messages
    ), "the failed entry must carry the preflight message"
    assert_counter("alpha", "failed")
    assert_counter("beta", "not_attempted")


def test_keyboard_interrupt_records_interrupted_detail(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An interruption is reported without inventing a registry state."""
    caplog.set_level(logging.INFO)

    with pytest.raises(KeyboardInterrupt):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(interrupt=frozenset({"alpha"}))),
            live=True,
        )

    assert any(
        "Failed (1): alpha@0.1.0 (registry unknown): "
        "interrupted; registry state unknown" in message
        for message in caplog.messages
    ), "an interruption must use the interrupted detail"
    assert_counter("alpha", "failed")


def test_missing_staged_root_is_attributed_to_the_current_crate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pre-spawn preparation failure is recorded against its crate."""
    caplog.set_level(logging.INFO)
    real_resolve = publish_pipeline.resolve_staged_crate_root

    def _resolve(crate: object, plan: object, staging_root: Path) -> Path:
        """Fail resolution for beta, as a removed staged root would."""
        name = typ.cast("WorkspaceCrate", crate).name
        if name == "beta":
            message = "staged crate root is missing"
            raise PublishPreparationError(message)
        return real_resolve(
            typ.cast("WorkspaceCrate", crate),
            typ.cast("PublishPlan", plan),
            staging_root,
        )

    monkeypatch.setattr(publish_pipeline, "resolve_staged_crate_root", _resolve)

    with pytest.raises(PublishPreflightError):
        run_publish(tmp_path, runner=cargo_runner(CargoScript()), live=True)

    assert any(
        "Failed (1): beta@0.1.0 (registry unknown): "
        "staged crate root is missing" in message
        for message in caplog.messages
    ), "the missing root must be attributed to beta"
    assert_counter("alpha", "published")
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")


def test_empty_plan_reports_no_publishable_crates(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A plan with nothing to publish says so and records no counters."""
    caplog.set_level(logging.INFO)
    root = (tmp_path / "workspace").resolve()
    workspace = make_workspace(root, make_crate(root, "alpha", publish_flag=False))

    run_publish(
        tmp_path,
        runner=CallTrackingRunner(),
        live=False,
        options=RunOptions(workspace=workspace),
    )

    assert "Publish outcome summary (dry-run): no publishable crates" in (
        caplog.messages
    ), "an empty plan must be reported explicitly"
    assert not any(
        name == PUBLISH_CRATE_METRIC for name, _labels in metrics.snapshot()
    ), "an empty plan records no publish.crate counters"


def test_option_validation_failure_is_reported(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An invalid option combination still produces a plan-unavailable report."""
    caplog.set_level(logging.ERROR)
    report_path = tmp_path / "summary.json"

    with pytest.raises(PublishPreflightError, match="only valid in dry-run mode"):
        run_publish(
            tmp_path,
            runner=CallTrackingRunner(),
            live=True,
            options=RunOptions(
                summary_json=report_path,
                allow_unpublished_workspace_deps=True,
            ),
        )

    assert any(
        message.startswith(PLAN_UNAVAILABLE_MESSAGE) for message in caplog.messages
    ), "the validation failure must be summarized"
    report = report_path.read_text(encoding="utf-8")
    assert '"plan_available": false' in report, (
        "the requested JSON report must record the pre-plan failure"
    )
    assert not metrics.snapshot(), "no plan exists, so no counters may be recorded"


def test_preflight_failure_reports_plan_unavailable_without_counters(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pre-plan failure is explained and never invents crate counts."""
    caplog.set_level(logging.ERROR)

    def _fail(*_args: object, **_kwargs: object) -> None:
        """Fail the preflight before planning."""
        message = "preflight failed"
        raise PublishPreflightError(message)

    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _fail)

    with pytest.raises(PublishPreflightError):
        run_publish(tmp_path, runner=CallTrackingRunner(), live=False)

    assert any(
        message.startswith(f"{PLAN_UNAVAILABLE_MESSAGE}: preflight failed")
        for message in caplog.messages
    ), "a pre-plan failure must be reported with its error"
    assert not metrics.snapshot(), "no plan exists, so no counters may be recorded"


def test_finalizer_failure_preserves_a_successful_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A reporting bug must not fail an otherwise successful publish."""
    caplog.set_level(logging.WARNING)

    def _explode(_self: PublishOutcomeFinalizer) -> None:
        """Fail the finalizer as a reporting bug would."""
        message = "reporting exploded"
        raise RuntimeError(message)

    monkeypatch.setattr(PublishOutcomeFinalizer, "emit", _explode)

    summary = run_publish(tmp_path, runner=cargo_runner(CargoScript()), live=False)

    assert summary.startswith("Publish plan for"), (
        "the publish result must survive a reporting failure"
    )
    assert any(
        "Could not report publish outcomes" in message for message in caplog.messages
    ), "the reporting failure must be logged as a warning"


def test_finalizer_failure_does_not_mask_a_publish_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The original publish exception must win over a reporting failure."""

    def _explode(_self: PublishOutcomeFinalizer) -> None:
        """Fail the finalizer as a reporting bug would."""
        message = "reporting exploded"
        raise RuntimeError(message)

    monkeypatch.setattr(PublishOutcomeFinalizer, "emit", _explode)

    with pytest.raises(PublishPreflightError, match="cargo package failed"):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(fail_package=frozenset({"alpha"}))),
            live=False,
        )


@pytest.mark.parametrize("live", [False, True], ids=["dry-run", "live"])
def test_summary_json_resolves_relative_to_the_workspace(
    tmp_path: Path, *, live: bool
) -> None:
    """A relative report path follows the workspace root, not the process cwd."""
    summary_path = Path("out/publish-summary.json")

    run_publish(
        tmp_path,
        runner=cargo_runner(CargoScript()),
        live=live,
        options=RunOptions(summary_json=summary_path),
    )

    written = (tmp_path / "workspace" / summary_path).read_text(encoding="utf-8")
    assert '"plan_available": true' in written, (
        "the report must record that a plan was available"
    )
    assert '"status": "succeeded"' in written, (
        "the report must record the successful status"
    )


def test_excluded_crates_are_reported_as_skips_not_outcomes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A configured exclusion is listed separately and never counted."""
    caplog.set_level(logging.INFO)
    root = (tmp_path / "workspace").resolve()
    workspace: WorkspaceGraph = make_workspace(root, *make_dependency_chain(root))

    run_publish(
        tmp_path,
        runner=cargo_runner(CargoScript()),
        live=False,
        options=RunOptions(
            configuration=make_config(exclude=("beta",)),
            workspace=workspace,
        ),
    )

    assert "Skipped via publish.exclude (1): beta@0.1.0" in caplog.messages, (
        "the excluded crate must be listed separately"
    )
    assert_counter("beta", "dry_run_ok", value=0)
    assert (
        metrics.counter_value(
            PUBLISH_CRATE_METRIC, crate="beta", outcome="not_attempted"
        )
        == 0
    ), "an excluded crate must not get any outcome series"


def test_live_publish_failure_reports_outcome_and_json(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A live publish-phase failure is classified and written to JSON."""
    caplog.set_level(logging.INFO)
    report = tmp_path / "summary.json"

    with pytest.raises(PublishError):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(fail_publish=frozenset({"beta"}))),
            live=True,
            options=RunOptions(summary_json=report),
        )

    assert summary_messages(caplog) == [
        HEADER_LIVE_PARTIAL,
        "Published (1): alpha@0.1.0",
        (
            "Failed (1): beta@0.1.0 (registry unknown): cargo publish failed "
            "for crate beta@0.1.0 (registry unknown) with exit code 1: "
            "publish failed"
        ),
        "Not attempted (1): gamma@0.1.0",
    ], "a publish-phase failure must not be reported as a package failure"
    assert_counter("alpha", "published")
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert {entry["crate"]: entry["outcome"] for entry in payload["crates"]} == {
        "alpha": "published",
        "beta": "failed",
        "gamma": "not_attempted",
    }, "the JSON report must record the publish-phase outcomes"


def test_live_publish_interrupt_records_interrupted_detail_and_json(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A live publish-phase interruption is reported without a guessed registry."""
    caplog.set_level(logging.INFO)
    report = tmp_path / "summary.json"

    with pytest.raises(KeyboardInterrupt):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(interrupt_publish=frozenset({"beta"}))),
            live=True,
            options=RunOptions(summary_json=report),
        )

    assert any(
        "Failed (1): beta@0.1.0 (registry unknown): "
        "interrupted; registry state unknown" in message
        for message in caplog.messages
    ), "a publish-phase interruption must use the interrupted detail"
    assert_counter("alpha", "published")
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")
    payload = json.loads(report.read_text(encoding="utf-8"))
    beta = next(entry for entry in payload["crates"] if entry["crate"] == "beta")
    assert beta["outcome"] == "failed", (
        "the interrupted crate must be reported as failed"
    )
    assert beta["detail"] == "interrupted; registry state unknown", (
        "the interrupted detail must reach the JSON report"
    )


def test_abort_failure_preserves_the_publish_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failing ledger abort must not mask the original publish error."""
    caplog.set_level(logging.WARNING)

    def _explode(_self: PublishLedger, _error: BaseException) -> None:
        """Fail ledger abort the way an unexpected exception would."""
        message = "abort exploded"
        raise RuntimeError(message)

    monkeypatch.setattr(PublishLedger, "abort", _explode)

    with pytest.raises(PublishPreflightError, match="cargo package failed"):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(fail_package=frozenset({"alpha"}))),
            live=False,
        )

    assert any(
        "Could not record publish outcome details" in message
        for message in caplog.messages
    ), "a ledger abort failure must be logged and suppressed"
