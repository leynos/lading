"""Execute per-crate publication pipelines for :mod:`lading.commands.publish`.

The coordinator prepares a plan and staged workspace, then delegates live and
dry-run sequencing here. This module applies package/publish actions through
an injected runner; :mod:`lading.commands.publish_execution` owns the concrete
subprocess adapter used by the default runner.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import time
import typing as typ

from lading.commands.cargo_output_adapter import (
    CargoAlreadyPublishedFailure,
    CargoIndexLookupFailure,
    CargoSubprocessResult,
    parse_already_published_failure,
    parse_index_lookup_failure,
)
from lading.commands.cargo_registry_output import extract_published_registry
from lading.commands.publish_errors import PublishError, PublishPreflightError
from lading.commands.publish_execution import (
    _CargoInvocation,
    _run_timed_cargo,
)
from lading.commands.publish_execution import (
    _invoke as _invoke,
)
from lading.commands.publish_index_check import (
    _format_cargo_failure_message,
    _IndexMissingVersionHandling,
)
from lading.commands.publish_index_check import (
    _handle_index_missing_version as _raw_handle_index_missing_version,
)
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_outcomes import (
    PhaseName,
    PhaseResult,
    PublishLedger,
    crate_label,
    registry_label,
)
from lading.commands.publish_sccache import SccacheSession, create_session
from lading.commands.publish_staging_tree import resolve_staged_crate_root

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_execution import _TimedCargoResult
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_staging_types import PublishPreparation
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


@dc.dataclass(frozen=True, slots=True)
class _PublishExecutionOptions:
    """Runtime flags that affect cargo package/publish invocations."""

    live: bool
    allow_dirty: bool
    allow_unpublished_workspace_deps: bool = False
    sccache_stats: bool = False
    sccache_stats_json: Path | None = None


@dc.dataclass(frozen=True, slots=True)
class _DispatchRequest:
    """Inputs for one publication dispatch.

    Bundling them keeps the dispatcher's signature small and lets the
    run-owned outcome ledger travel with the execution handles it belongs to.
    """

    plan: PublishPlan
    preparation: PublishPreparation
    options: _PublishExecutionOptions
    runner: CommandRunner
    ledger: PublishLedger | None = None


@dc.dataclass(frozen=True, slots=True)
class _PublicationPipelineState:
    """Shared immutable state for cargo package and publish invocations."""

    plan: PublishPlan
    preparation: PublishPreparation
    options: _PublishExecutionOptions
    clock: cabc.Callable[[], float] = time.perf_counter
    sccache: SccacheSession | None = None
    ledger: PublishLedger | None = None

    def position(self, crate: WorkspaceCrate) -> str:
        """Return the crate's ``n/total`` position in publish order."""
        return f"{self.plan.publishable.index(crate) + 1}/{len(self.plan.publishable)}"


class _PhaseCompletion(typ.NamedTuple):
    """The result of one cargo phase, with any registry Cargo reported."""

    result: PhaseResult
    registry: str | None = None


def _handle_index_missing_version(
    failure: CargoIndexLookupFailure,
    *,
    plan: PublishPlan,
    options: _PublishExecutionOptions,
    crate_display: str | None = None,
) -> None:
    """Delegate using the phase-appropriate error class."""
    error_cls = (
        PublishError if failure.subcommand == "publish" else PublishPreflightError
    )
    _raw_handle_index_missing_version(
        failure,
        handling=_IndexMissingVersionHandling(
            plan=plan,
            options=options,
            logger=LOGGER,
            crate_display=crate_display,
        ),
        error_cls=error_cls,
    )


class _CrateAction(typ.Protocol):
    """Action applied to each crate in the publication pipeline."""

    def __call__(
        self,
        crate: WorkspaceCrate,
        state: _PublicationPipelineState,
        *,
        runner: CommandRunner,
    ) -> _PhaseCompletion:
        """Process a single staged crate from the pipeline."""


def _for_each_publishable_crate(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
    action: _CrateAction,
    phase: PhaseName,
) -> None:
    """Apply *action* to every publishable crate in pipeline order."""
    for crate in state.plan.publishable:
        ledger = state.ledger
        if ledger is not None:
            ledger.begin_phase(crate, phase)
        completion = action(crate, state, runner=runner)
        if ledger is not None:
            ledger.complete_phase(
                crate, phase, completion.result, registry=completion.registry
            )


def _package_publishable_crates(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> None:
    """Package each publishable crate in order using the staged workspace."""
    _for_each_publishable_crate(
        state, runner=runner, action=_package_crate, phase="package"
    )


def _package_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> _PhaseCompletion:
    """Package one publishable crate using the staged workspace."""
    plan = state.plan
    options = state.options
    package_args: tuple[str, ...] = ("--allow-dirty",) if options.allow_dirty else ()
    crate_root = resolve_staged_crate_root(crate, plan, state.preparation.staging_root)
    position = state.position(crate)
    label = crate_label(crate)
    LOGGER.info("Running cargo package for crate %s (%s)", label, position)
    result = _run_timed_cargo(
        _CargoInvocation(("cargo", "package", *package_args), crate_root, crate.name),
        runner=runner,
        clock=state.clock,
    )
    if state.sccache is not None:
        state.sccache.record(crate.name, "package", result.elapsed_seconds)
    if result.exit_code == 0:
        LOGGER.info(
            "Successfully packaged crate %s (%s) in %.1fs",
            label,
            position,
            result.elapsed_seconds,
        )
        return _PhaseCompletion(PhaseResult.SUCCEEDED)
    lookup_failure = parse_index_lookup_failure(
        crate_name=crate.name,
        subcommand="package",
        result=CargoSubprocessResult(
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
        ),
    )
    if lookup_failure is not None:
        _handle_index_missing_version(
            lookup_failure,
            plan=plan,
            options=options,
            crate_display=label,
        )
        return _PhaseCompletion(PhaseResult.DOWNGRADED)
    message = _format_cargo_failure_message(
        "package", label, result.exit_code, result.streams
    )
    LOGGER.error(message)
    raise PublishPreflightError(message)


def _publish_crates(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> None:
    """Publish each crate in order, respecting dry-run vs live mode."""
    _for_each_publishable_crate(
        state, runner=runner, action=_publish_crate, phase="publish"
    )


def _publish_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> _PhaseCompletion:
    """Publish one crate from the staged workspace."""
    plan = state.plan
    options = state.options
    publish_args: list[str] = []
    if options.allow_dirty:
        publish_args.append("--allow-dirty")
    if not options.live:
        publish_args.append("--dry-run")
    publish_args_tuple = tuple(publish_args)
    crate_root = resolve_staged_crate_root(crate, plan, state.preparation.staging_root)
    LOGGER.info(
        "Running cargo publish%s for crate %s (%s)",
        "" if options.live else " --dry-run",
        crate_label(crate),
        state.position(crate),
    )
    result = _run_timed_cargo(
        _CargoInvocation(
            ("cargo", "publish", *publish_args_tuple), crate_root, crate.name
        ),
        runner=runner,
        clock=state.clock,
    )
    if state.sccache is not None:
        state.sccache.record(crate.name, "publish", result.elapsed_seconds)
    return _handle_publish_result(crate, result, state=state)


def _live_registry(
    crate: WorkspaceCrate, result: _TimedCargoResult, *, live: bool
) -> str | None:
    """Return the registry evidence for a successful live publish."""
    if not live:
        return None
    return extract_published_registry(
        crate_name=crate.name,
        crate_version=crate.version,
        result=CargoSubprocessResult(
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
        ),
    )


def _log_publish_success(
    crate: WorkspaceCrate,
    result: _TimedCargoResult,
    *,
    state: _PublicationPipelineState,
    registry: str | None,
) -> None:
    """Log the mode-appropriate publish success line."""
    label = crate_label(crate)
    if state.options.live:
        LOGGER.info(
            "Successfully published crate %s to %s (%s) in %.1fs",
            label,
            registry_label(registry),
            state.position(crate),
            result.elapsed_seconds,
        )
        return
    LOGGER.info(
        "Dry-run publish succeeded for crate %s (%s) in %.1fs; %s",
        label,
        state.position(crate),
        result.elapsed_seconds,
        registry_label(None),
    )


def _handle_publish_failure(
    crate: WorkspaceCrate,
    result: _TimedCargoResult,
    *,
    state: _PublicationPipelineState,
) -> _PhaseCompletion:
    """Classify a non-zero ``cargo publish`` result."""
    cargo_result = CargoSubprocessResult(
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
    )
    already_published_failure: CargoAlreadyPublishedFailure | None = (
        parse_already_published_failure(cargo_result)
    )
    if already_published_failure is not None:
        LOGGER.warning(
            "Crate %s is already published at %s; skipping",
            crate_label(crate),
            registry_label(None),
        )
        return _PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)
    lookup_failure = parse_index_lookup_failure(
        crate_name=crate.name,
        subcommand="publish",
        result=cargo_result,
    )
    if lookup_failure is not None:
        # cargo publish --dry-run packages internally and hits the same
        # crates.io index lookup as cargo package, so honour the override
        # consistently across both phases.
        _handle_index_missing_version(
            lookup_failure,
            plan=state.plan,
            options=state.options,
            crate_display=crate_label(crate),
        )
        return _PhaseCompletion(PhaseResult.DOWNGRADED)

    message = _format_cargo_failure_message(
        "publish", crate_label(crate), result.exit_code, result.streams
    )
    LOGGER.error(message)
    raise PublishError(message)


def _handle_publish_result(
    crate: WorkspaceCrate,
    result: _TimedCargoResult,
    *,
    state: _PublicationPipelineState,
) -> _PhaseCompletion:
    """Handle a completed ``cargo publish`` invocation."""
    if result.exit_code != 0:
        return _handle_publish_failure(crate, result, state=state)
    registry = _live_registry(crate, result, live=state.options.live)
    _log_publish_success(crate, result, state=state, registry=registry)
    return _PhaseCompletion(PhaseResult.SUCCEEDED, registry)


def _execute_live_publication_pipeline(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> None:
    """Package and publish each crate before moving to the next crate."""
    plan = state.plan
    completed: list[str] = []
    for crate in plan.publishable:
        label = crate_label(crate)
        LOGGER.info("Live pipeline: starting crate %s", label)
        try:
            _begin_phase(state, crate, "package")
            _record_phase(
                state,
                crate,
                "package",
                _package_crate(crate, state, runner=runner),
            )
            _begin_phase(state, crate, "publish")
            _record_phase(
                state,
                crate,
                "publish",
                _publish_crate(crate, state, runner=runner),
            )
        except PublishPreparationError as exc:
            # Preparation failures escape the preflight/publish error taxonomy;
            # normalize them so the live pipeline reports a single abort class.
            LOGGER.exception(*_live_pipeline_abort_log_args(crate, completed, plan))
            raise PublishPreflightError(str(exc)) from exc
        except PublishPreflightError:
            LOGGER.exception(*_live_pipeline_abort_log_args(crate, completed, plan))
            raise
        LOGGER.info("Live pipeline: completed crate %s", label)
        completed.append(label)


def _begin_phase(
    state: _PublicationPipelineState, crate: WorkspaceCrate, phase: PhaseName
) -> None:
    """Mark a live phase in progress when the pipeline owns a ledger."""
    ledger = state.ledger
    if ledger is not None:
        ledger.begin_phase(crate, phase)


def _record_phase(
    state: _PublicationPipelineState,
    crate: WorkspaceCrate,
    phase: PhaseName,
    completion: _PhaseCompletion,
) -> None:
    """Record a live phase result when the pipeline owns a ledger."""
    ledger = state.ledger
    if ledger is None:
        return
    ledger.complete_phase(crate, phase, completion.result, registry=completion.registry)


def _live_pipeline_abort_log_args(
    crate: WorkspaceCrate,
    completed: cabc.Sequence[str],
    plan: PublishPlan,
) -> tuple[str, str, str, int, int, str]:
    """Return structured log arguments for a live-pipeline abort."""
    return (
        "Live pipeline: aborted on crate %s (%s) — %d/%d crates completed (%s)",
        crate_label(crate),
        registry_label(None),
        len(completed),
        len(plan.publishable),
        ", ".join(completed) if completed else "none",
    )


def _run_dry_run_phase(
    phase_name: str,
    action: cabc.Callable[[], None],
) -> None:
    """Run one dry-run phase, normalising preparation errors at the boundary."""
    try:
        action()
    except PublishPreparationError as exc:
        LOGGER.exception("Dry-run pipeline: %s phase failed", phase_name)
        raise PublishPreflightError(str(exc)) from exc
    except PublishPreflightError:
        LOGGER.exception("Dry-run pipeline: %s phase failed", phase_name)
        raise


def _dispatch_publication(request: _DispatchRequest) -> None:
    """Route to the live or dry-run publication pipeline.

    Design note (issue #72): this helper is more than a relocated branch.
    It owns the operator-facing pipeline-mode log line, sequences the
    dry-run two-phase pipeline (package everything, then publish
    everything), and gives tests a single seam to exercise mode dispatch
    without driving ``run()`` end to end. Inlining it would push ``run()``
    back toward the complexity ceiling that prompted the extraction.

    The request's ``ledger`` is the run-owned outcome ledger; when supplied,
    every attempted phase is recorded exactly once.
    """
    plan = request.plan
    options = request.options
    runner = request.runner
    sccache = create_session(options, runner=runner, workspace_root=plan.workspace_root)
    if sccache is not None:
        sccache.begin()
    state = _PublicationPipelineState(
        plan,
        request.preparation,
        options,
        sccache=sccache,
        ledger=request.ledger,
    )
    try:
        if options.live:
            LOGGER.info("Publication mode: live (interleaved per-crate pipeline)")
            _execute_live_publication_pipeline(state, runner=runner)
            return

        LOGGER.info("Publication mode: dry-run (batched two-phase pipeline)")
        _run_dry_run_phase(
            "packaging", lambda: _package_publishable_crates(state, runner=runner)
        )
        LOGGER.info("Dry-run pipeline: packaging complete; starting publish phase")
        _run_dry_run_phase("publish", lambda: _publish_crates(state, runner=runner))
    finally:
        if sccache is not None:
            sccache.finish()
