"""Execute per-crate publication pipelines for :mod:`lading.commands.publish`.

The coordinator prepares a plan and staged workspace, then delegates live and
dry-run sequencing here. This module applies package/publish actions through
an injected runner; :mod:`lading.commands.publish_execution` owns the concrete
subprocess adapter used by the default runner.
"""

import collections.abc as cabc
import logging
import typing as typ

from lading.commands import publish_archive_check, publish_execution
from lading.commands.publish_archive_outcomes import ArchiveOutcome
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    PublishPreflightError,
)
from lading.commands.publish_errors import (
    PublishError as PublishError,
)
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_options import (
    PublishExecutionOptions as _PublishExecutionOptions,
)
from lading.commands.publish_options import _DispatchRequest as _DispatchRequest
from lading.commands.publish_options import (
    _PublicationPipelineState as _PublicationPipelineState,
)
from lading.commands.publish_outcomes import (
    PhaseName,
    PhaseResult,
    crate_label,
    registry_label,
)
from lading.commands.publish_result import (
    PhaseCompletion as _PhaseCompletion,
)
from lading.commands.publish_result import (
    PublishResultRequest,
    handle_package_failure,
)
from lading.commands.publish_result import (
    handle_publish_result as _handle_publish_result_impl,
)
from lading.commands.publish_sccache import create_session
from lading.commands.publish_staging_tree import resolve_staged_crate_root
from lading.commands.publish_target_dir import output_flags

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_target_dir import ArchiveSnapshot
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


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


def _cargo_flags(
    options: _PublishExecutionOptions, crate_root: Path
) -> tuple[str, ...]:
    """Return the flags ``cargo package`` and ``cargo publish`` share."""
    output = options.archive_output
    return (
        *(("--allow-dirty",) if options.allow_dirty else ()),
        # With digests, a digest only means something against a fixed lockfile
        # and a fixed registry. `--registry crates-io` stops Cargo's own
        # configuration (`[registry] default`) from sending the upload, or the
        # dependency resolution, anywhere lading cannot compare against.
        *(("--locked", "--registry", "crates-io") if options.locked else ()),
        *(output_flags(output, cwd=crate_root) if output is not None else ()),
    )


def _run_recorded_cargo(
    invocation: publish_execution._CargoInvocation,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
) -> publish_execution._TimedCargoResult:
    """Run one timed cargo invocation and record it with the sccache session."""
    result = publish_execution._run_timed_cargo(
        invocation,
        runner=runner,
        clock=state.clock,
        sink=state.options.metric_sink,
    )
    if state.sccache is not None:
        state.sccache.record(
            invocation.crate_name, invocation.subcommand, result.elapsed_seconds
        )
    return result


def _snapshot_before_cargo(
    options: _PublishExecutionOptions,
    crate: WorkspaceCrate,
    phase: publish_archive_check.ArchivePhase,
) -> tuple[publish_archive_check.ArchiveVerifier, ArchiveSnapshot] | None:
    """Capture the archive check and record an abort before Cargo runs."""
    verifier, output = options.verifier, options.archive_output
    if verifier is not None:
        if output is None:
            message = "Checked publication needs a private Cargo output directory"
            raise ArchiveUnavailableError(message)
        try:
            return verifier, verifier.snapshot_archive(crate, output, phase)
        except ArchiveUnavailableError:
            verifier.recorder.record(
                crate, ArchiveOutcome.UNAVAILABLE, "archive path could not be inspected"
            )
            raise
    return None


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
        and verifier.settle_published(crate)
        is publish_archive_check.PublishedDecision.SKIP
    ):
        return _PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)
    crate_root = resolve_staged_crate_root(crate, plan, state.preparation.staging_root)
    package_args = _cargo_flags(options, crate_root)
    position = state.position(crate)
    label = crate_label(crate)
    captured = _snapshot_before_cargo(options, crate, publish_archive_check.PACKAGED)
    LOGGER.info("Running cargo package for crate %s (%s)", label, position)
    result = _run_recorded_cargo(
        publish_execution._CargoInvocation(
            ("cargo", "package", *package_args), crate_root, crate.name
        ),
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
        if captured is not None:
            verifier, previous = captured
            verifier.check_archive(
                crate, publish_archive_check.PACKAGED, previous=previous
            )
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
    _publish_crate(crate, state, runner=runner, decision=decision)


def _publish_crate(
    crate: WorkspaceCrate,
    state: _PublicationPipelineState,
    *,
    runner: CommandRunner,
    decision: PhaseResult | None = None,
) -> _PhaseCompletion:
    """Publish one crate unless its package phase found a matching upload."""
    if decision is PhaseResult.ALREADY_PUBLISHED:
        skipped = _PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)
        _record_phase(state, crate, "publish", skipped)
        return skipped
    options = state.options
    crate_root = resolve_staged_crate_root(
        crate, state.plan, state.preparation.staging_root
    )
    dry_run_args = () if options.live else ("--dry-run",)
    publish_args = _cargo_flags(options, crate_root) + dry_run_args
    phase = (
        publish_archive_check.UPLOADED
        if options.live
        else publish_archive_check.DRY_RUN_PUBLISH
    )
    captured = _snapshot_before_cargo(options, crate, phase)
    LOGGER.info(
        "Running cargo publish%s for crate %s (%s)",
        "" if options.live else " --dry-run",
        crate_label(crate),
        state.position(crate),
    )
    result = _run_recorded_cargo(
        publish_execution._CargoInvocation(
            ("cargo", "publish", *publish_args), crate_root, crate.name
        ),
        state,
        runner=runner,
    )
    completion = _handle_publish_result(
        crate, result, state=state, crate_root=crate_root
    )
    _record_phase(state, crate, "publish", completion)
    if captured is not None and completion.result is PhaseResult.SUCCEEDED:
        verifier, previous = captured
        verifier.check_archive(crate, phase, previous=previous)
    return completion


def _handle_publish_result(
    crate: WorkspaceCrate,
    result: publish_execution._TimedCargoResult,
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
