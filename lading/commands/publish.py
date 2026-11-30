"""Coordinate the ``lading publish`` workflow.

``run()`` is the command entry point used by the CLI. It loads configuration
and the workspace graph, applies the working-tree guard, performs preflight
checks, creates a publication plan, stages that plan, and dispatches package
and publish operations. The coordinator delegates workspace copies to
:mod:`lading.commands.publish_staging`, the tree guard to
:mod:`lading.commands.publish_worktree`, and per-crate execution to
:mod:`lading.commands.publish_pipeline`; the latter uses
:mod:`lading.commands.publish_execution` for its default subprocess runner.

The per-crate outcome summary is emitted from a ``finally`` block, so it
accompanies success, an exception, and ``KeyboardInterrupt``. ``SIGTERM`` and
hard termination stop the process before that block runs, and a CLI
workspace-discovery failure happens before ``run`` is entered, so neither can
produce a summary.
"""

import dataclasses as dc
import logging
import os
import tempfile
import typing as typ
from pathlib import Path

from lading import config as config_module
from lading.commands import (
    publish_credentials,
    publish_pipeline,
    publish_preflight,
    publish_staging,
    publish_staging_types,
    publish_worktree,
)
from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_manifest import _apply_strip_patch_strategy
from lading.commands.publish_outcome_finalizer import PublishOutcomeFinalizer
from lading.commands.publish_outcomes import PublishLedger
from lading.commands.publish_plan import (
    PublishPlan,
    format_plan,
    plan_publication,
)
from lading.commands.publish_plan import (
    PublishPlanError as PublishPlanError,
)
from lading.utils.path import normalize_workspace_root

if typ.TYPE_CHECKING:
    from lading.commands.publish_skip import SkipPreflightDecision
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)

_DIRTY_LIVE_PUBLISH_WARNING = (
    "Live publish is allowed from a dirty working tree; Lading skips the "
    "working-tree check and passes --allow-dirty to cargo. Uploaded crate "
    "versions may not match any commit or tag."
)


@dc.dataclass(frozen=True, slots=True)
class PublishOptions:
    """Runtime configuration for publish planning, staging, and checks.

    Attributes
    ----------
    allow_dirty : bool
        Whether publication permits a workspace with uncommitted changes.
        The library default stays :data:`True` for direct callers; the CLI
        resolves it per mode, forbidding a dirty tree for ``--live`` and
        allowing one for dry runs.
    live : bool
        Whether to invoke ``cargo publish`` without ``--dry-run``.
    build_directory : Path | None
        Optional parent directory for the staged workspace.
    preserve_symlinks : bool
        Whether staging copies symbolic links as links rather than targets.
    cleanup : bool
        Whether the staged workspace is removed when publication ends.
        Defaults to :data:`True`; a staged copy is the whole workspace plus
        its verify build, and leaving it behind filled a 1.9 TB volume
        (issue #269). Set it to :data:`False`, or pass ``--keep-staging``, to
        retain the copy for debugging; the path is then logged.
    configuration : LadingConfig | None
        Optional loaded configuration used instead of loading it from disk.
    workspace : WorkspaceGraph | None
        Optional discovered workspace graph used instead of rediscovery.
    command_runner : CommandRunner | None
        Optional command runner, primarily for dependency injection and tests.
    allow_unpublished_workspace_deps : bool
        Whether dry-run index failures for planned workspace dependencies become
        warnings rather than preflight failures.
    sccache_stats : bool
        Whether to collect compiler-cache statistics for cargo invocations.
    sccache_stats_json : Path | None
        Optional JSON report destination for compiler-cache statistics.
    skip_preflight : SkipPreflightDecision | None
        Optional explicit decision, with its provenance, about skipping the
        preflight auxiliary builds and the cargo check/test pair. When
        ``None``, the ``[preflight] skip`` setting decides.
    summary_json : Path | None
        Optional JSON report destination for the per-crate outcome summary.
        A relative path resolves against the workspace root.
    """

    allow_dirty: bool = True
    live: bool = False
    build_directory: Path | None = None
    preserve_symlinks: bool = True
    cleanup: bool = True
    configuration: LadingConfig | None = None
    workspace: WorkspaceGraph | None = None
    command_runner: CommandRunner | None = None
    allow_unpublished_workspace_deps: bool = False
    sccache_stats: bool = False
    sccache_stats_json: Path | None = None
    skip_preflight: SkipPreflightDecision | None = None
    summary_json: Path | None = None


def _ensure_configuration(
    configuration: LadingConfig | None, workspace_root: Path
) -> LadingConfig:
    """Return the active configuration, loading it from disk when required."""
    if configuration is not None:
        return configuration
    try:
        return config_module.current_configuration()
    except config_module.ConfigurationNotLoadedError:
        return config_module.load_configuration(workspace_root)


def _ensure_workspace(
    workspace: WorkspaceGraph | None, workspace_root: Path
) -> WorkspaceGraph:
    """Return the workspace graph rooted at ``workspace_root``."""
    if workspace is not None:
        return workspace
    from lading.workspace import WorkspaceModelError, load_workspace

    try:
        return load_workspace(workspace_root)
    except FileNotFoundError as exc:  # pragma: no cover - defensive
        message = f"Workspace root not found: {workspace_root}"
        raise WorkspaceModelError(message) from exc


def _validate_publication_options(options: PublishOptions) -> None:
    """Raise for invalid publish option combinations."""
    if options.live and options.allow_unpublished_workspace_deps:
        message = (
            "Unpublished workspace dependency override is only valid in dry-run "
            "mode. Live publish requires all dependency packages to be "
            "available on crates.io before the dependent crate is published."
        )
        LOGGER.error(message)
        raise PublishPreflightError(message)
    if options.allow_unpublished_workspace_deps:
        LOGGER.info(
            "Allowing unpublished workspace dependencies during dry-run publish"
        )


def _run_live_credential_gate(
    options: PublishOptions,
    configuration: LadingConfig,
    workspace: WorkspaceGraph | None,
    workspace_root: Path,
) -> None:
    """Check the registries the plan will publish to before the pre-flight.

    The graph is loaded here when the caller supplied none, but the result is
    deliberately not returned: pre-flight ``aux_build`` commands may change
    manifests, so planning must rediscover the workspace afterwards.
    """
    active_workspace = _ensure_workspace(workspace, workspace_root)
    publish_credentials.ensure_publish_credentials(
        workspace_root=workspace_root,
        configuration=configuration,
        workspace=active_workspace,
        options=publish_credentials.CredentialCheckOptions(
            environ=os.environ,
            staging_parent=_staging_config_root(options),
        ),
    )


def _staging_config_root(options: PublishOptions) -> Path:
    """Return the staging parent whose Cargo configuration Cargo may read."""
    if options.build_directory is None:
        return Path(tempfile.gettempdir())
    return Path(options.build_directory).expanduser().resolve(strict=False)


def _preflight_request(
    options: PublishOptions,
    configuration: LadingConfig,
    runner: CommandRunner,
) -> publish_preflight.PreflightRequest:
    """Bundle the pre-flight inputs this publish run was configured with."""
    return publish_preflight.PreflightRequest(
        configuration=configuration,
        runner=runner,
        skip=options.skip_preflight,
    )


def _check_working_tree(
    root_path: Path, configuration: LadingConfig, runner: CommandRunner
) -> None:
    """Run the worktree guard with the configured pre-flight environment."""
    publish_worktree._verify_clean_working_tree(
        root_path,
        runner=runner,
        env=publish_preflight._build_preflight_environment(
            configuration.preflight.env_overrides
        ),
    )


def _verify_working_tree_policy(
    root_path: Path,
    options: PublishOptions,
    configuration: LadingConfig,
    runner: CommandRunner,
) -> None:
    """Apply the resolved dirty-tree policy before the pre-flight.

    A live publish that explicitly allows a dirty tree is irreversible in a way
    an operator should see once in the log. The guard runs before the
    pre-flight and independently of ``--skip-preflight``.
    """
    if options.live and options.allow_dirty:
        LOGGER.warning(_DIRTY_LIVE_PUBLISH_WARNING)
    if options.allow_dirty:
        return
    _check_working_tree(root_path, configuration, runner)


def _resolve_summary_json(root_path: Path, summary_json: Path | None) -> Path | None:
    """Resolve a relative summary path against the workspace root."""
    if summary_json is None:
        return None
    return root_path / summary_json


@dc.dataclass(frozen=True, slots=True)
class _PlanRequest:
    """Inputs for validating and planning one publication run."""

    root_path: Path
    configuration: LadingConfig | None
    workspace: WorkspaceGraph | None
    options: PublishOptions
    runner: CommandRunner


@dc.dataclass(frozen=True, slots=True)
class _PlannedRun:
    """The plan, ledger, and configuration a run proceeds with."""

    plan: PublishPlan
    ledger: PublishLedger
    configuration: LadingConfig


@dc.dataclass(frozen=True, slots=True)
class _StageRequest:
    """Inputs for staging and dispatching one planned publication."""

    plan: PublishPlan
    configuration: LadingConfig
    options: PublishOptions
    runner: CommandRunner
    ledger: PublishLedger


@dc.dataclass(frozen=True, slots=True)
class _FinalReport:
    """The evidence the run finalizer reports on."""

    plan: PublishPlan | None
    ledger: PublishLedger | None
    live: bool
    summary_json: Path | None
    error: BaseException | None


def _finalize_publication(report: _FinalReport) -> None:
    """Abort any unfinished phase, then emit the run's outcome report."""
    try:
        if report.ledger is not None and report.error is not None:
            report.ledger.abort(report.error)
    except Exception:
        LOGGER.warning(
            "Could not record publish outcome details; the publish result stands",
            exc_info=True,
        )
    PublishOutcomeFinalizer(
        plan=report.plan,
        ledger=report.ledger,
        live=report.live,
        summary_json=report.summary_json,
        error=report.error,
    ).emit()


# refused_by: merge_ladder_exhausted · collision: `)` +31 more
def _prepare_publication(request: _PlanRequest) -> _PlannedRun:
    """Validate options, run preflight, and build the publication plan."""
    # Validation belongs inside the reporting boundary: an invalid option
    # combination is a failed run, and the operator asked for a summary.
    _validate_publication_options(request.options)
    configuration = _ensure_configuration(request.configuration, request.root_path)
    _verify_working_tree_policy(
        request.root_path, request.options, configuration, request.runner
    )
    active_workspace = request.workspace
    if request.options.live:
        _run_live_credential_gate(
            request.options, configuration, active_workspace, request.root_path
        )
    publish_preflight._run_preflight_checks(
        request.root_path,
        _preflight_request(request.options, configuration, request.runner),
    )
    # Pre-flight aux builds may add crates or change dependency edges, so plan
    # from the manifests as they are now. A caller-supplied graph is kept; the
    # live gate's throwaway graph is deliberately not returned.
    active_workspace = _ensure_workspace(active_workspace, request.root_path)
    plan = plan_publication(
        active_workspace, configuration, workspace_root=request.root_path
    )
    if not request.options.allow_dirty:
        # Pre-flight and workspace discovery both run commands in the live
        # workspace, so re-check immediately before staging copies it.
        _check_working_tree(request.root_path, configuration, request.runner)
    return _PlannedRun(
        plan=plan,
        ledger=PublishLedger(live=request.options.live, crates=plan.publishable),
        configuration=configuration,
    )


def _stage_and_dispatch(request: _StageRequest) -> str:
    """Stage the workspace, dispatch publication, and render the result."""
    plan = request.plan
    # The staged tree lives no longer than this block: a publish that raises
    # or is interrupted must not leave its workspace copy behind.
    with publish_staging.staged_workspace(
        plan,
        options=request.options,
        stage_exclude=request.configuration.publish.stage_exclude,
    ) as staged:
        _apply_strip_patch_strategy(
            staged.staging_root,
            plan,
            request.configuration.publish.strip_patches,
        )
        execution_options = publish_pipeline._PublishExecutionOptions(
            live=request.options.live,
            allow_dirty=request.options.allow_dirty,
            allow_unpublished_workspace_deps=request.options.allow_unpublished_workspace_deps,
            sccache_stats=request.options.sccache_stats,
            sccache_stats_json=request.options.sccache_stats_json,
            environ=os.environ,
        )
        publish_pipeline._dispatch_publication(
            publish_pipeline._DispatchRequest(
                plan=plan,
                preparation=staged.preparation,
                options=execution_options,
                runner=request.runner,
                ledger=request.ledger,
            )
        )
        plan_message = format_plan(
            plan, strip_patches=request.configuration.publish.strip_patches
        )
    # Summarised after the block, not inside it. The removal happens as the
    # block exits, and a removal can fail: asking `request.options.cleanup`
    # from within would report a tree as gone whenever `shutil.rmtree` raised.
    summary_lines = publish_staging_types.format_preparation_summary(
        staged.preparation, retained=staged.retained
    )
    return f"{plan_message}\n\n" + "\n".join(summary_lines)


def _execute_publication(
    root_path: Path,
    configuration: LadingConfig | None,
    workspace: WorkspaceGraph | None,
    options: PublishOptions,
) -> str:
    """Execute the publication once the entry point has normalized its inputs."""
    summary_json = _resolve_summary_json(root_path, options.summary_json)
    command_runner = options.command_runner or publish_pipeline._invoke
    plan: PublishPlan | None = None
    ledger: PublishLedger | None = None
    error: BaseException | None = None
    rendered = ""
    try:
        planned = _prepare_publication(
            _PlanRequest(
                root_path=root_path,
                configuration=configuration or options.configuration,
                workspace=workspace or options.workspace,
                options=options,
                runner=command_runner,
            )
        )
        plan, ledger = planned.plan, planned.ledger
        rendered = _stage_and_dispatch(
            _StageRequest(
                plan=plan,
                configuration=planned.configuration,
                options=options,
                runner=command_runner,
                ledger=ledger,
            )
        )
    except BaseException as exc:
        error = exc
        raise
    finally:
        _finalize_publication(
            _FinalReport(
                plan=plan,
                ledger=ledger,
                live=options.live,
                summary_json=summary_json,
                error=error,
            )
        )
    LOGGER.info("Publish workflow completed successfully for workspace %s", root_path)
    return rendered


def run(
    workspace_root: Path,
    configuration: LadingConfig | None = None,
    workspace: WorkspaceGraph | None = None,
    *,
    options: PublishOptions | None = None,
) -> str:
    """Plan, stage, and execute publication from a workspace root.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the Cargo workspace to publish.
    configuration : LadingConfig | None
        Optional configuration that overrides configuration loaded from the
        workspace.
    workspace : WorkspaceGraph | None
        Optional pre-discovered workspace graph for publication planning.
    options : PublishOptions | None, optional
        Runtime flags controlling preflight, staging, cleanup, and publication.
        When omitted, the default dry-run configuration is used.

    Returns
    -------
    str
        Human-readable publication plan and staged-workspace summary.

    Raises
    ------
    PublishCredentialsError
        When ``options.live`` is true and a target registry has no resolvable
        credentials. The check runs before the pre-flight, so no build or
        package work is wasted.
    PublishPreflightError
        When an option combination is invalid, the working tree is dirty and
        the resolved policy forbids it, or a pre-flight check fails.
    """
    root_path = normalize_workspace_root(workspace_root)
    LOGGER.info("Starting publish workflow for workspace %s", root_path)
    effective_options = PublishOptions() if options is None else options
    return _execute_publication(root_path, configuration, workspace, effective_options)
