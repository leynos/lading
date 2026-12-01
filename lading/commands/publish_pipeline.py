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

from lading.commands.publish_archive_check import (
    DRY_RUN_PUBLISH,
    PACKAGED,
    UPLOADED,
    PublishedDecision,
)
from lading.commands.publish_archive_outcomes import ArchiveOutcome
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    PublishPreflightError,
)
from lading.commands.publish_errors import (
    PublishError as PublishError,
)
from lading.commands.publish_execution import (
    _CargoInvocation,
    _run_timed_cargo,
)
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_outcomes import (
    PhaseName,
    PhaseResult,
    PublishLedger,
    crate_label,
    registry_label,
)
from lading.commands.publish_result import (
    PhaseCompletion as _PhaseCompletion,
)
from lading.commands.publish_result import (
    PublishExecutionOptions as _PublishExecutionOptions,
)
from lading.commands.publish_result import (
    PublishResultRequest,
    handle_package_failure,
)
from lading.commands.publish_result import (
    handle_publish_result as _handle_publish_result_impl,
)
from lading.commands.publish_sccache import SccacheSession, create_session
from lading.commands.publish_staging_tree import resolve_staged_crate_root

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_archive_check import ArchivePhase, ArchiveVerifier
    from lading.commands.publish_execution import _TimedCargoResult
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_staging_types import PublishPreparation
    from lading.commands.publish_target_dir import ArchiveSnapshot
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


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


def _package_publishable_crates(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> dict[str, PhaseResult]:
    """Package crates in plan order and return their publication decisions."""
    decisions: dict[str, PhaseResult] = {}
    for crate in state.plan.publishable:
        _begin_phase(state, crate, "package")
        completion = _package_crate(crate, state, runner=runner)
        _record_phase(state, crate, "package", completion)
        decisions[crate.name] = completion.result
    return decisions


def _cargo_flags(options: _PublishExecutionOptions) -> tuple[str, ...]:
    """Return the flags ``cargo package`` and ``cargo publish`` share."""
    return (
        *(("--allow-dirty",) if options.allow_dirty else ()),
        # With digests, a digest only means something against a fixed lockfile
        # and a fixed registry. `--registry crates-io` stops Cargo's own
        # configuration (`[registry] default`) from sending the upload, or the
        # dependency resolution, anywhere lading cannot compare against.
        *(("--locked", "--registry", "crates-io") if options.locked else ()),
    )


def _run_recorded_cargo(
    invocation: _CargoInvocation,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> _TimedCargoResult:
    """Run one timed cargo invocation and record it with the sccache session."""
    result = _run_timed_cargo(
        invocation, runner=runner, clock=state.clock, redact=state.options.redact
    )
    if state.sccache is not None:
        state.sccache.record(
            invocation.crate_name, invocation.subcommand, result.elapsed_seconds
        )
    return result


def _snapshot_before_cargo(
    verifier: ArchiveVerifier,
    crate: WorkspaceCrate,
    crate_root: Path,
    phase: ArchivePhase,
) -> ArchiveSnapshot:
    """Inspect the candidate paths and record an abort before Cargo runs."""
    try:
        return verifier.snapshot_archive(crate, crate_root, phase)
    except ArchiveUnavailableError:
        verifier.recorder.record(
            crate, ArchiveOutcome.UNAVAILABLE, "archive path could not be inspected"
        )
        raise


def _package_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> _PhaseCompletion:
    """Package one publishable crate using the staged workspace."""
    plan = state.plan
    options = state.options
    verifier = options.verifier
    if (
        verifier is not None
        and verifier.settle_published(crate) is PublishedDecision.SKIP
    ):
        return _PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)
    package_args = _cargo_flags(options)
    crate_root = resolve_staged_crate_root(crate, plan, state.preparation.staging_root)
    position = state.position(crate)
    label = crate_label(crate)
    previous = (
        None
        if verifier is None
        else _snapshot_before_cargo(verifier, crate, crate_root, PACKAGED)
    )
    LOGGER.info("Running cargo package for crate %s (%s)", label, position)
    result = _run_recorded_cargo(
        _CargoInvocation(("cargo", "package", *package_args), crate_root, crate.name),
        state,
        runner=runner,
    )
    if result.exit_code == 0:
        LOGGER.info(
            "Successfully packaged crate %s (%s) in %.1fs",
            label,
            position,
            result.elapsed_seconds,
        )
        if verifier is not None:
            verifier.check_archive(crate, crate_root, PACKAGED, previous=previous)
        return _PhaseCompletion(PhaseResult.SUCCEEDED)
    return handle_package_failure(
        PublishResultRequest(crate, result, options, position, plan, crate_root)
    )


def _publish_crates(
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
    decisions: cabc.Mapping[str, PhaseResult] | None = None,
) -> None:
    """Publish crates in plan order using the packaging phase decisions."""
    recorded = {} if decisions is None else decisions
    for crate in state.plan.publishable:
        _publish_planned_crate(
            crate, state, runner=runner, decision=recorded.get(crate.name)
        )


def _publish_planned_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
    decision: PhaseResult | None,
) -> None:
    """Execute and record one crate's publish phase."""
    _begin_phase(state, crate, "publish")
    completion = _publish_crate(crate, state, runner=runner, decision=decision)
    _record_phase(state, crate, "publish", completion)


def _publish_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
    decision: PhaseResult | None = None,
) -> _PhaseCompletion:
    """Publish one crate unless its package phase found a matching upload."""
    if decision is PhaseResult.ALREADY_PUBLISHED:
        return _PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)
    options = state.options
    publish_args = (*_cargo_flags(options), *(() if options.live else ("--dry-run",)))
    crate_root = resolve_staged_crate_root(
        crate, state.plan, state.preparation.staging_root
    )
    verifier = options.verifier
    phase = UPLOADED if options.live else DRY_RUN_PUBLISH
    previous = (
        None
        if verifier is None
        else _snapshot_before_cargo(verifier, crate, crate_root, phase)
    )
    LOGGER.info(
        "Running cargo publish%s for crate %s (%s)",
        "" if options.live else " --dry-run",
        crate_label(crate),
        state.position(crate),
    )
    result = _run_recorded_cargo(
        _CargoInvocation(("cargo", "publish", *publish_args), crate_root, crate.name),
        state,
        runner=runner,
    )
    completion = _handle_publish_result(
        crate, result, state=state, crate_root=crate_root
    )
    if verifier is not None and completion.result is PhaseResult.SUCCEEDED:
        verifier.check_archive(crate, crate_root, phase, previous=previous)
    return completion


def _handle_publish_result(
    crate: WorkspaceCrate,
    result: _TimedCargoResult,
    *,
    state: _PublicationPipelineState,
    crate_root: Path,
) -> _PhaseCompletion:
    """Delegate publish-result classification for one completed invocation."""
    return _handle_publish_result_impl(
        PublishResultRequest(
            crate=crate,
            result=result,
            options=state.options,
            position=state.position(crate),
            plan=state.plan,
            crate_root=crate_root,
        )
    )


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
            completion = _package_crate(crate, state, runner=runner)
            _record_phase(state, crate, "package", completion)
            _publish_planned_crate(
                crate, state, runner=runner, decision=completion.result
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


def _run_dry_run_phase[Result](
    phase_name: str,
    action: cabc.Callable[[], Result],
) -> Result:
    """Run one dry-run phase, normalising preparation errors at the boundary."""
    try:
        return action()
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
        decisions = _run_dry_run_phase(
            "packaging", lambda: _package_publishable_crates(state, runner=runner)
        )
        LOGGER.info("Dry-run pipeline: packaging complete; starting publish phase")
        _run_dry_run_phase(
            "publish",
            lambda: _publish_crates(state, runner=runner, decisions=decisions),
        )
    finally:
        if sccache is not None:
            sccache.finish()
