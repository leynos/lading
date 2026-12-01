"""Unit tests for per-crate cargo timing in the publish pipeline (issue #251).

Each ``cargo package`` and ``cargo publish`` invocation is timed so a slow
verify build can be attributed to its crate. The success log line carries the
elapsed seconds and every invocation, successful or not, records one
observation under :data:`lading.commands.publish_execution.CARGO_DURATION_METRIC`.
"""

import collections.abc as cabc
import itertools
import logging
import typing as typ

import pytest

from lading.commands import publish_execution, publish_pipeline, publish_result
from lading.commands.publish_errors import PublishError, PublishPreflightError
from lading.commands.publish_metrics import PublishMetrics
from lading.commands.publish_outcomes import crate_label
from lading.utils import metrics

from .conftest import CallTrackingRunner, make_failing_runner

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_staging import PublishPreparation
    from lading.workspace import WorkspaceCrate


def _fixed_clock(*ticks: float) -> cabc.Callable[[], float]:
    """Return a clock yielding ``ticks`` in order, then repeating the last."""
    sequence = itertools.chain(ticks, itertools.repeat(ticks[-1]))
    return lambda: next(sequence)


class _TimingCase(typ.NamedTuple):
    """One timed publish action with its expected progress message."""

    action: cabc.Callable[..., object]
    live: bool
    subcommand: str
    expected_message: str


_TIMING_CASES = (
    pytest.param(
        _TimingCase(
            action=publish_pipeline._package_crate,
            live=False,
            subcommand="package",
            expected_message="Successfully packaged crate alpha@0.1.0 (1/3) in 2.5s",
        ),
        id="package",
    ),
    pytest.param(
        _TimingCase(
            action=publish_pipeline._publish_crate,
            live=False,
            subcommand="publish",
            expected_message=(
                "Dry-run publish succeeded for crate alpha@0.1.0 (1/3) "
                "in 2.5s; registry unknown"
            ),
        ),
        id="publish-dry-run",
    ),
    pytest.param(
        _TimingCase(
            action=publish_pipeline._publish_crate,
            live=True,
            subcommand="publish",
            expected_message=(
                "Successfully published crate alpha@0.1.0 to registry unknown "
                "(1/3) in 2.5s"
            ),
        ),
        id="publish-live",
    ),
)


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def _alpha_state(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
    *,
    live: bool,
) -> tuple[publish_pipeline._PublicationPipelineState, WorkspaceCrate]:
    """Return the pipeline state and the ``alpha`` crate for one invocation.

    Returns
    -------
    tuple[publish_pipeline._PublicationPipelineState, WorkspaceCrate]
        A state whose clock advances by 2.5 s across one invocation, and the
        ``alpha`` crate from its plan.
    """
    plan, preparation, _staging_root = publish_plan_and_prep
    alpha = next(crate for crate in plan.publishable if crate.name == "alpha")
    state = publish_pipeline._PublicationPipelineState(
        plan,
        preparation,
        publish_pipeline._PublishExecutionOptions(live=live, allow_dirty=True),
        clock=_fixed_clock(10.0, 12.5),
    )
    return state, alpha


@pytest.mark.parametrize("case", _TIMING_CASES)
def test_success_logs_elapsed_seconds_and_records_duration(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
    caplog: pytest.LogCaptureFixture,
    case: _TimingCase,
) -> None:
    """The success line carries the elapsed time and one duration is recorded."""
    caplog.set_level(logging.INFO, logger=publish_pipeline.LOGGER.name)
    caplog.set_level(logging.INFO, logger=publish_result.LOGGER.name)
    state, alpha = _alpha_state(publish_plan_and_prep, live=case.live)

    case.action(alpha, state, runner=CallTrackingRunner())

    assert case.expected_message in caplog.messages, (
        f"expected the success line with elapsed seconds; got {caplog.messages}"
    )
    assert metrics.duration_stats(
        publish_execution.CARGO_DURATION_METRIC,
        subcommand=case.subcommand,
        crate="alpha",
    ) == metrics.DurationStats(count=1, total_seconds=2.5), (
        f"one 2.5 s observation expected for cargo {case.subcommand} alpha"
    )


class _FailureCase(typ.NamedTuple):
    """One publish action expected to fail with a specific exception type."""

    action: cabc.Callable[..., object]
    subcommand: str
    error: type[Exception]


_FAILURE_CASES = (
    pytest.param(
        _FailureCase(publish_pipeline._package_crate, "package", PublishPreflightError),
        id="package",
    ),
    pytest.param(
        _FailureCase(publish_pipeline._publish_crate, "publish", PublishError),
        id="publish",
    ),
)


@pytest.mark.parametrize("case", _FAILURE_CASES)
def test_failed_invocation_still_records_duration(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
    case: _FailureCase,
) -> None:
    """A failing cargo invocation is still attributed to its crate and phase."""
    state, alpha = _alpha_state(publish_plan_and_prep, live=False)

    with pytest.raises(case.error):
        case.action(alpha, state, runner=make_failing_runner(stderr="boom"))

    assert metrics.duration_stats(
        publish_execution.CARGO_DURATION_METRIC,
        subcommand=case.subcommand,
        crate="alpha",
    ) == metrics.DurationStats(count=1, total_seconds=2.5), (
        f"the failed cargo {case.subcommand} must record one 2.5 s observation"
    )


@pytest.mark.parametrize("case", _FAILURE_CASES)
def test_raising_runner_still_records_duration(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
    case: _FailureCase,
) -> None:
    """A runner that raises (for example a spawn failure) is still timed."""
    state, alpha = _alpha_state(publish_plan_and_prep, live=False)

    def _raising_runner(*_args: object, **_kwargs: object) -> tuple[int, str, str]:
        """Raise a PublishPreflightError as if cargo could not be spawned."""
        message = "cargo could not be spawned"
        raise PublishPreflightError(message)

    with pytest.raises(PublishPreflightError):
        case.action(alpha, state, runner=_raising_runner)

    assert metrics.duration_stats(
        publish_execution.CARGO_DURATION_METRIC,
        subcommand=case.subcommand,
        crate="alpha",
    ) == metrics.DurationStats(count=1, total_seconds=2.5), (
        f"the raising cargo {case.subcommand} must record one 2.5 s observation"
    )


class _PublishPhaseLines(typ.NamedTuple):
    """The publish-phase log prefixes for one pipeline mode."""

    live: bool
    start_prefix: str
    success_prefix: str


_PUBLISH_PHASE_LINES = (
    pytest.param(
        _PublishPhaseLines(
            live=False,
            start_prefix="Running cargo publish --dry-run for crate",
            success_prefix="Dry-run publish succeeded for crate",
        ),
        id="dry-run",
    ),
    pytest.param(
        _PublishPhaseLines(
            live=True,
            start_prefix="Running cargo publish for crate",
            success_prefix="Successfully published crate",
        ),
        id="live",
    ),
)


@pytest.mark.parametrize("lines", _PUBLISH_PHASE_LINES)
def test_publish_progress_lines_carry_position_and_elapsed_time(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
    caplog: pytest.LogCaptureFixture,
    lines: _PublishPhaseLines,
) -> None:
    """Every crate's publish start and success lines carry n/total and seconds."""
    caplog.set_level(logging.INFO, logger=publish_pipeline.LOGGER.name)
    caplog.set_level(logging.INFO, logger=publish_result.LOGGER.name)
    plan, preparation, _staging_root = publish_plan_and_prep
    state = publish_pipeline._PublicationPipelineState(
        plan,
        preparation,
        publish_pipeline._PublishExecutionOptions(live=lines.live, allow_dirty=True),
        clock=_fixed_clock(*(float(tick) for tick in range(0, 40, 5))),
    )

    publish_pipeline._publish_crates(state, runner=CallTrackingRunner())

    total = len(plan.publishable)
    expected: list[str] = []
    for index, crate in enumerate(plan.publishable, start=1):
        label = crate_label(crate)
        expected.append(f"{lines.start_prefix} {label} ({index}/{total})")
        if lines.live:
            expected.append(
                f"{lines.success_prefix} {label} to registry unknown "
                f"({index}/{total}) in 5.0s"
            )
        else:
            expected.append(
                f"{lines.success_prefix} {label} ({index}/{total}) in 5.0s; "
                "registry unknown"
            )
    assert caplog.messages == expected, "one start and one success line per crate"


def test_each_crate_records_its_own_duration(
    publish_plan_and_prep: tuple[PublishPlan, PublishPreparation, Path],
) -> None:
    """Durations are keyed by crate, so the summary carries one record each."""
    plan, preparation, _staging_root = publish_plan_and_prep

    publish_pipeline._package_publishable_crates(
        publish_pipeline._PublicationPipelineState(
            plan,
            preparation,
            publish_pipeline._PublishExecutionOptions(live=False, allow_dirty=True),
        ),
        runner=CallTrackingRunner(),
    )

    for crate in plan.publishable:
        stats = metrics.duration_stats(
            publish_execution.CARGO_DURATION_METRIC,
            subcommand="package",
            crate=crate.name,
        )
        assert stats.count == 1, f"{crate.name} should carry exactly one observation"


def test_duration_label_uses_the_checked_display_redactor(tmp_path: Path) -> None:
    """The at-exit metrics summary can outlive the checked logging hook."""
    invocation = publish_execution._CargoInvocation(
        ("cargo", "package"), tmp_path, "example-crate"
    )
    publish_execution._run_timed_cargo(
        invocation,
        runner=CallTrackingRunner(),
        clock=_fixed_clock(10.0, 12.5),
        sink=PublishMetrics(
            redact=lambda text: text.replace("example-crate", "<redacted>")
        ),
    )

    assert metrics.duration_stats(
        publish_execution.CARGO_DURATION_METRIC,
        subcommand="package",
        crate="<redacted>",
    ) == metrics.DurationStats(count=1, total_seconds=2.5), (
        "persist the redacted label for later rendering"
    )
    assert metrics.duration_stats(
        publish_execution.CARGO_DURATION_METRIC,
        subcommand="package",
        crate="example-crate",
    ) == metrics.DurationStats(count=0, total_seconds=0.0), (
        "the registry must not retain the original label"
    )
