"""Telemetry-failure contracts for the staging boundary.

Telemetry is best-effort: a broken clock or recorder must not fail a staging,
block the copy, or replace the staging error the caller needs. These tests use
the public entry points and assert the recorded outcome and the staged tree
survive.
"""

import collections.abc as cabc
import shutil
import typing as typ

import pytest

from lading.commands import publish_staging, publish_staging_telemetry
from tests.unit.publish_staging_plan_fixtures import metric_plan, staging_options

if typ.TYPE_CHECKING:
    from tests.unit.conftest import PreparationFixtures


class _FailingRecorder:
    """Recorder double whose storage is unavailable."""

    def record(self, *, outcome: str, duration_seconds: float) -> None:
        """Fail as an unavailable metrics backend does."""
        del outcome, duration_seconds
        message = "recorder unavailable"
        raise RuntimeError(message)


def _assert_telemetry_failure_logged(caplog: pytest.LogCaptureFixture) -> None:
    """Assert the telemetry failure was reported."""
    assert any(
        "telemetry failed" in record.getMessage() for record in caplog.records
    ), "the telemetry failure must be logged"


def _clock_failing_after_start(reads: cabc.Iterator[float]) -> cabc.Callable[[], float]:
    """Return a clock that yields one start time and then fails."""

    def fail_after_start() -> float:
        """Return the start time once, then fail as an exhausted clock does."""
        try:
            return next(reads)
        except StopIteration:
            message = "clock unavailable"
            raise RuntimeError(message) from None

    return fail_after_start


def test_a_failing_recorder_does_not_break_staging(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A telemetry failure must not fail a staging that succeeded."""
    plan = metric_plan(preparation_fixtures)
    telemetry = publish_staging_telemetry.StagingTelemetry(recorder=_FailingRecorder())

    with publish_staging.staged_workspace(
        plan, options=staging_options(preparation_fixtures), telemetry=telemetry
    ) as staged:
        assert staged.staging_root.is_dir(), "the copy must complete"

    assert not staged.staging_root.exists(), "cleanup must still remove the tree"


def test_a_clock_that_fails_on_the_second_read_keeps_the_refusal(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A clock that fails after the start must not replace a refusal."""
    plan = metric_plan(preparation_fixtures)
    telemetry = publish_staging_telemetry.StagingTelemetry(
        clock=_clock_failing_after_start(iter([100.0]))
    )

    with (
        pytest.raises(publish_staging.PublishPreparationError),
        publish_staging.staged_workspace(
            plan,
            options=staging_options(preparation_fixtures),
            stage_exclude=("alpha",),
            telemetry=telemetry,
        ),
    ):
        pass

    _assert_telemetry_failure_logged(caplog)


def test_a_clock_that_fails_on_the_second_read_completes_the_copy(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A clock that fails after the start must not stop the copy."""
    plan = metric_plan(preparation_fixtures)
    telemetry = publish_staging_telemetry.StagingTelemetry(
        clock=_clock_failing_after_start(iter([100.0]))
    )

    with publish_staging.staged_workspace(
        plan, options=staging_options(preparation_fixtures), telemetry=telemetry
    ) as staged:
        assert staged.staging_root.is_dir(), "the copy must complete"

    _assert_telemetry_failure_logged(caplog)
    assert not staged.staging_root.exists(), "cleanup must still remove the tree"


def test_a_failing_clock_does_not_block_staging(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A broken clock must not stop the copy from running."""
    plan = metric_plan(preparation_fixtures)

    def broken_clock() -> float:
        """Fail as an unavailable monotonic clock does."""
        message = "clock unavailable"
        raise RuntimeError(message)

    telemetry = publish_staging_telemetry.StagingTelemetry(clock=broken_clock)

    with publish_staging.staged_workspace(
        plan,
        options=staging_options(preparation_fixtures, cleanup=False),
        telemetry=telemetry,
    ) as staged:
        assert staged.staging_root.is_dir(), "the copy must run without a clock"

    shutil.rmtree(staged.staging_root)


def test_a_failing_recorder_does_not_replace_the_staging_error(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """The staging error must survive a recorder that also fails."""
    plan = metric_plan(preparation_fixtures)
    telemetry = publish_staging_telemetry.StagingTelemetry(recorder=_FailingRecorder())

    with (
        pytest.raises(publish_staging.PublishPreparationError),
        publish_staging.staged_workspace(
            plan,
            options=staging_options(preparation_fixtures),
            stage_exclude=("alpha",),
            telemetry=telemetry,
        ),
    ):
        pass
