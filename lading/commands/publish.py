"""Coordinate the ``lading publish`` workflow.

``run()`` is the command entry point used by the CLI. It loads configuration
and the workspace graph, performs preflight checks, creates a publication plan,
stages that plan, and dispatches package and publish operations. The coordinator
delegates workspace copies to :mod:`lading.commands.publish_staging` and
per-crate execution to :mod:`lading.commands.publish_pipeline`; the latter uses
:mod:`lading.commands.publish_execution` for its default subprocess runner.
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
)
from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_manifest import _apply_strip_patch_strategy
from lading.commands.publish_plan import PublishPlanError as PublishPlanError
from lading.commands.publish_plan import format_plan, plan_publication
from lading.utils.path import normalize_workspace_root

if typ.TYPE_CHECKING:
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_skip import SkipPreflightDecision
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)


@dc.dataclass(frozen=True, slots=True)
class PublishOptions:
    """Runtime configuration for publish planning, staging, and checks.

    Attributes
    ----------
    allow_dirty : bool
        Whether preflight checks permit a workspace with uncommitted changes.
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


def _stage_and_publish(
    plan: PublishPlan,
    options: PublishOptions,
    configuration: LadingConfig,
    runner: CommandRunner,
) -> tuple[str, str]:
    """Stage the workspace, dispatch publication, and render both summaries."""
    # The staged tree lives no longer than this block: a publish that raises
    # or is interrupted must not leave its copy of the workspace behind.
    with publish_staging.staged_workspace(
        plan,
        options=options,
        stage_exclude=configuration.publish.stage_exclude,
    ) as staged:
        _apply_strip_patch_strategy(
            staged.staging_root, plan, configuration.publish.strip_patches
        )
        execution_options = publish_pipeline._PublishExecutionOptions(
            live=options.live,
            allow_dirty=options.allow_dirty,
            allow_unpublished_workspace_deps=options.allow_unpublished_workspace_deps,
            sccache_stats=options.sccache_stats,
            sccache_stats_json=options.sccache_stats_json,
            environ=os.environ,
        )
        publish_pipeline._dispatch_publication(
            plan, staged.preparation, options=execution_options, runner=runner
        )
        plan_message = format_plan(
            plan, strip_patches=configuration.publish.strip_patches
        )
    # Summarised after the block, not inside it. The removal happens as the
    # block exits, and a removal can fail: asking ``options.cleanup`` from
    # within would report a tree as gone whenever ``shutil.rmtree`` raised.
    summary_lines = publish_staging_types.format_preparation_summary(
        staged.preparation, retained=staged.retained
    )
    return plan_message, "\n".join(summary_lines)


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
        allow_dirty=options.allow_dirty,
        configuration=configuration,
        runner=runner,
        skip=options.skip_preflight,
    )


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
        When an option combination is invalid or a pre-flight check fails.
    """
    root_path = normalize_workspace_root(workspace_root)
    LOGGER.info("Starting publish workflow for workspace %s", root_path)
    effective_options = PublishOptions() if options is None else options
    _validate_publication_options(effective_options)
    active_configuration = _ensure_configuration(
        configuration or effective_options.configuration, root_path
    )
    command_runner = effective_options.command_runner or publish_pipeline._invoke
    active_workspace = workspace or effective_options.workspace
    if effective_options.live:
        _run_live_credential_gate(
            effective_options, active_configuration, active_workspace, root_path
        )
    publish_preflight._run_preflight_checks(
        root_path,
        _preflight_request(effective_options, active_configuration, command_runner),
    )
    # Pre-flight aux builds may add crates or change dependency edges, so plan
    # from the manifests as they are now. A caller-supplied graph is kept.
    active_workspace = _ensure_workspace(active_workspace, root_path)
    plan = plan_publication(
        active_workspace, active_configuration, workspace_root=root_path
    )
    plan_message, summary = _stage_and_publish(
        plan, effective_options, active_configuration, command_runner
    )
    LOGGER.info("Publish workflow completed successfully for workspace %s", root_path)
    return f"{plan_message}\n\n{summary}"
