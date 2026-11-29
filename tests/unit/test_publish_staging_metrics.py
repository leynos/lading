"""Metric contracts for the staging boundary.

Staging is the slowest step of a publish, and its cost depends on what
``publish.stage_exclude`` leaves out. These tests pin the two observations that
make a slow or refused staging attributable in the run's metric summary.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import shutil
import typing as typ
from pathlib import Path

import pytest

from lading.commands import (
    publish_stage_exclude,
    publish_staging,
    publish_staging_telemetry,
    publish_staging_tree,
)
from lading.utils import metrics
from tests.unit.publish_staging_plan_fixtures import (
    metric_plan,
    staging_options,
)

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from tests.unit.conftest import PreparationFixtures


@pytest.fixture(autouse=True)
def reset_staging_metrics() -> cabc.Iterator[None]:
    """Start and finish each test with an empty metrics registry."""
    metrics.reset()
    yield
    metrics.reset()


@dc.dataclass(frozen=True, slots=True)
class _RecordingRecorder:
    """Collect the records the staging boundary hands to its recorder."""

    records: list[tuple[str, float]] = dc.field(default_factory=list)

    def record(self, *, outcome: str, duration_seconds: float) -> None:
        """Append one recorded attempt."""
        self.records.append((outcome, duration_seconds))


def _assert_outcome(outcome: str, *, expect_duration: bool = True) -> None:
    """Assert one counter increment, and optionally one duration, for ``outcome``."""
    assert (
        metrics.counter_value(publish_staging_telemetry.STAGING_METRIC, outcome=outcome)
        == 1
    ), f"staging must be counted once as {outcome!r}"
    if expect_duration:
        assert (
            metrics.duration_stats(
                publish_staging_telemetry.STAGING_DURATION_METRIC
            ).count
            == 1
        ), f"a {outcome!r} attempt must still record its duration"


def test_staging_records_duration_and_success(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A completed copy is counted once as a success and timed once."""
    plan = metric_plan(preparation_fixtures)

    with publish_staging.staged_workspace(
        plan, options=staging_options(preparation_fixtures)
    ):
        pass

    _assert_outcome("success")


def test_staging_uses_the_injected_clock(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """The recorded duration is measured with the clock seam, not wall time."""
    plan = metric_plan(preparation_fixtures)
    recorder = _RecordingRecorder()
    ticks = iter([100.0, 102.5])

    telemetry = publish_staging_telemetry.StagingTelemetry(
        clock=lambda: next(ticks), recorder=recorder
    )
    with publish_staging.staged_workspace(
        plan,
        options=staging_options(preparation_fixtures, cleanup=False),
        telemetry=telemetry,
    ) as staged:
        pass

    assert recorder.records == [("success", pytest.approx(2.5))], (
        "the recorded duration must use the injected clock"
    )
    assert staged.staging_root.exists(), "cleanup=False must retain the tree"
    shutil.rmtree(staged.staging_root)


def test_staging_records_an_inspection_failure(
    monkeypatch: pytest.MonkeyPatch,
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A workspace that cannot be read is counted apart from a refusal."""
    plan = metric_plan(preparation_fixtures)

    def unreadable(*_args: object, **_kwargs: object) -> None:
        """Fail as an unreadable workspace does during link inspection."""
        message = "cannot read link"
        raise PermissionError(message)

    monkeypatch.setattr(publish_stage_exclude, "_reject_excluded_manifests", unreadable)

    with (
        pytest.raises(publish_staging.StageExcludeInspectionError),
        publish_staging.staged_workspace(
            plan, options=staging_options(preparation_fixtures), stage_exclude=(".git",)
        ),
    ):
        pass

    _assert_outcome("inspection_failed")


def test_staging_records_a_rejected_exclusion(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A pattern that removes a manifest is counted as rejected, not failed."""
    plan = metric_plan(preparation_fixtures)

    with (
        pytest.raises(publish_staging.PublishPreparationError),
        publish_staging.staged_workspace(
            plan,
            options=staging_options(preparation_fixtures),
            stage_exclude=("alpha",),
        ),
    ):
        pass

    _assert_outcome("rejected")


def test_staging_records_a_failed_copy(
    monkeypatch: pytest.MonkeyPatch,
    preparation_fixtures: PreparationFixtures,
) -> None:
    """An error other than a refused exclusion is counted as failed."""
    plan = metric_plan(preparation_fixtures)

    def fail_copy(*_args: object, **_kwargs: object) -> None:
        """Fail as the workspace copy does on an I/O error."""
        message = "copy failed"
        raise OSError(message)

    monkeypatch.setattr(publish_staging_tree, "copy_workspace_tree", fail_copy)

    with (
        pytest.raises(OSError, match="copy failed"),
        publish_staging.staged_workspace(
            plan, options=staging_options(preparation_fixtures)
        ),
    ):
        pass

    _assert_outcome("failed")


def test_staging_records_a_copy_io_failure_as_failed(
    monkeypatch: pytest.MonkeyPatch,
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A copy failure wrapped as a staging error is still counted as failed."""
    plan = metric_plan(preparation_fixtures)

    def deny_copy(*_args: object, **_kwargs: object) -> None:
        """Fail as an unreadable source file does during the copy."""
        error = PermissionError("permission denied")
        raise error

    monkeypatch.setattr(shutil, "copytree", deny_copy)

    with (
        pytest.raises(publish_staging.PublishPreparationError),
        publish_staging.staged_workspace(
            plan, options=staging_options(preparation_fixtures, cleanup=False)
        ),
    ):
        pass

    _assert_outcome("failed")


def test_staging_records_an_unreadable_workspace(
    monkeypatch: pytest.MonkeyPatch,
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A manifest that cannot be inspected is counted as an inspection failure."""
    plan = metric_plan(preparation_fixtures)
    manifest = plan.workspace_root / "alpha" / "Cargo.toml"
    real_lstat = Path.lstat

    def deny_link(self: Path) -> os.stat_result:
        """Fail the no-follow inspection of the crate manifest."""
        if self == manifest:
            error = PermissionError("permission denied")
            raise error
        return real_lstat(self)

    monkeypatch.setattr(Path, "lstat", deny_link)

    with (
        pytest.raises(publish_staging.StageExcludeInspectionError),
        publish_staging.staged_workspace(
            plan, options=staging_options(preparation_fixtures)
        ),
    ):
        pass

    _assert_outcome("inspection_failed")


def test_a_build_directory_inside_the_workspace_is_rejected(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A staging path inside the workspace is a refused configuration."""
    plan = metric_plan(preparation_fixtures)
    options = staging_options(
        preparation_fixtures, build_directory=plan.workspace_root / "staging"
    )

    with (
        pytest.raises(publish_staging.PublishPreparationError),
        publish_staging.staged_workspace(plan, options=options),
    ):
        pass

    _assert_outcome("rejected")


def test_staging_summary_payload_is_pinned(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
    snapshot: SnapshotAssertion,
) -> None:
    """The exit summary keeps the exact staging records operators read.

    The duration comes from the injected clock, so the snapshot pins the
    payload shape rather than wall time.
    """
    plan = metric_plan(preparation_fixtures)
    ticks = iter([100.0, 102.5])

    telemetry = publish_staging_telemetry.StagingTelemetry(clock=lambda: next(ticks))
    with publish_staging.staged_workspace(
        plan,
        options=staging_options(preparation_fixtures, cleanup=False),
        stage_exclude=("venv",),
        telemetry=telemetry,
    ) as staged:
        staged_root = staged.staging_root
    try:
        caplog.set_level(logging.INFO, logger="lading.utils.metrics")
        metrics.emit_summary()
    finally:
        shutil.rmtree(staged_root)

    summaries = [
        record.getMessage()
        for record in caplog.records
        if "metrics summary" in record.getMessage()
    ]
    assert len(summaries) == 1, "exactly one metrics summary line must be emitted"
    assert summaries[0] == snapshot, (
        "the staging summary payload must match the locked snapshot"
    )
