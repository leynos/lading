"""Prepare, stage and dispatch the ``lading publish`` workflow."""

import contextlib
import dataclasses as dc
import logging
import os
import tempfile
import typing as typ
from functools import partial
from pathlib import Path

from lading import config as config_module
from lading.commands import (
    publish_credentials,
    publish_digest_registry,
    publish_digest_report,
    publish_digest_run,
    publish_execution,
    publish_pipeline,
    publish_preflight,
    publish_staging,
    publish_worktree,
)
from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_manifest import _apply_strip_patch_strategy
from lading.commands.publish_options import PublishOptions as PublishOptions
from lading.commands.publish_options import validate_publication_options
from lading.commands.publish_outcome_finalizer import PublishOutcomeFinalizer
from lading.commands.publish_outcomes import PublishLedger
from lading.commands.publish_plan import PublishPlan, format_plan, plan_publication
from lading.commands.publish_plan import PublishPlanError as PublishPlanError
from lading.utils.log_redaction import protect_scope_logging
from lading.utils.path import normalize_workspace_root
from lading.utils.secret_scope import use_secrets
from lading.workspace import metadata as metadata_module

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.runtime import CommandRunner
    from lading.runtime.redacting_runner import CargoCredentialHomes
    from lading.utils.secret_scope import SecretScope
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)

_DIRTY_LIVE_PUBLISH_WARNING = (
    "Live publish is allowed from a dirty working tree; Lading skips the "
    "working-tree check and passes --allow-dirty to cargo. Uploaded crate "
    "versions may not match any commit or tag."
)


def _ensure_configuration(
    configuration: config_module.LadingConfig | None, workspace_root: Path
) -> config_module.LadingConfig:
    """Return the active configuration, loading it from disk when required."""
    if configuration is not None:
        return configuration
    try:
        return config_module.current_configuration()
    except config_module.ConfigurationNotLoadedError:
        return config_module.load_configuration(workspace_root)


def _ensure_workspace(
    workspace: WorkspaceGraph | None,
    workspace_root: Path,
    *,
    locked: bool = False,
    redact: cabc.Callable[[str], str] = str,
) -> WorkspaceGraph:
    """Return the workspace graph rooted at ``workspace_root``.

    ``locked`` makes discovery fail on a stale lockfile rather than update it.

    Returns
    -------
    WorkspaceGraph
        ``workspace`` when given, otherwise the discovered graph.
    """
    if workspace is not None:
        return workspace
    from lading.workspace import WorkspaceModelError, load_workspace

    discover = (
        partial(load_workspace, locked=True, redact=redact)
        if locked
        else load_workspace
    )
    try:
        return discover(workspace_root)
    except FileNotFoundError as exc:  # pragma: no cover - defensive
        message = f"Workspace root not found: {workspace_root}"
        raise WorkspaceModelError(message) from exc


def _execution_options(
    options: PublishOptions,
    verifier: ArchiveVerifier | None,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> publish_pipeline._PublishExecutionOptions:
    """Translate the public options into the pipeline's execution flags."""
    return publish_pipeline._PublishExecutionOptions(
        live=options.live,
        allow_dirty=options.allow_dirty,
        allow_unpublished_workspace_deps=options.allow_unpublished_workspace_deps,
        sccache_stats=options.sccache_stats,
        sccache_stats_json=options.sccache_stats_json,
        environ=os.environ,
        locked=options.expect_digests is not None,
        verifier=verifier,
        redact=redact,
    )


@dc.dataclass(frozen=True, slots=True)
class _Planning:
    """What it takes to plan publication, so it can be done at either point."""

    workspace: WorkspaceGraph | None
    configuration: config_module.LadingConfig
    workspace_root: Path
    # Discovery must not update Cargo.lock when digests are expected.
    locked: bool = False
    # Runs workspace discovery when this plan has to discover it, so metadata
    # output passes through the same redaction as every other command.
    runner: CommandRunner | None = None
    redact: cabc.Callable[[str], str] = str

    def workspace_graph(self) -> WorkspaceGraph:
        """Use the supplied graph or discover it through the checked runner."""
        scope = (
            contextlib.nullcontext()
            if self.runner is None
            else metadata_module.use_command_runner(self.runner)
        )
        with scope:
            if self.locked:
                return _ensure_workspace(
                    self.workspace, self.workspace_root, locked=True, redact=self.redact
                )
            return _ensure_workspace(self.workspace, self.workspace_root)

    def plan(self) -> PublishPlan:
        """Plan publication for the workspace (discovering it when needed)."""
        return plan_publication(
            self.workspace_graph(),
            self.configuration,
            workspace_root=self.workspace_root,
        )


@dc.dataclass(frozen=True, slots=True)
class _PreparedPublication:
    """The plan, configuration, verifier and main's run-owned ledger."""

    planning: _Planning
    plan: PublishPlan
    verifier: ArchiveVerifier | None
    ledger: PublishLedger


@dc.dataclass(frozen=True, slots=True)
class _PublicationRun:
    """The stable inputs and live display redactor for one run."""

    root: Path
    options: PublishOptions
    runner: CommandRunner
    scope: SecretScope | None
    cargo_home: CargoCredentialHomes | Path | None

    @property
    def redact(self) -> cabc.Callable[[str], str]:
        """Keep diagnostics current as subprocesses add to the scope."""
        return str if self.scope is None else self.scope.redact

    def check_working_tree(self, configuration: config_module.LadingConfig) -> None:
        """Run the worktree guard with the configured pre-flight environment."""
        publish_worktree._verify_clean_working_tree(
            self.root,
            runner=self.runner,
            env=publish_preflight._build_preflight_environment(
                configuration.preflight.env_overrides
            ),
        )


def _run_live_credential_gate(run: _PublicationRun, planning: _Planning) -> None:
    """Check the live registry before any pre-flight builds."""
    parent = (
        Path(tempfile.gettempdir())
        if run.options.build_directory is None
        else Path(run.options.build_directory).expanduser().resolve(strict=False)
    )
    publish_credentials.ensure_publish_credentials(
        workspace_root=run.root,
        configuration=planning.configuration,
        workspace=planning.workspace_graph(),
        options=publish_credentials.CredentialCheckOptions(
            environ=os.environ, staging_parent=parent
        ),
    )


def _prepare_publication(run: _PublicationRun) -> _PreparedPublication:
    """Check the source, resolve credentials, pre-flight and plan publication."""
    options = run.options
    validate_publication_options(options, logger=LOGGER)
    configuration = _ensure_configuration(options.configuration, run.root)
    if options.live and options.allow_dirty:
        LOGGER.warning(_DIRTY_LIVE_PUBLISH_WARNING)
    if not options.allow_dirty:
        run.check_working_tree(configuration)
    planning = _Planning(
        options.workspace,
        configuration,
        run.root,
        locked=options.expect_digests is not None,
        runner=publish_execution.discovery_runner(
            run.scope, run.cargo_home, options.command_runner
        ),
        redact=run.redact,
    )
    verifier = publish_digest_run.digest_checks(
        options.expect_digests,
        planning.plan,
        publish_digest_run.DigestCheckContext(
            run.root,
            run.runner,
            run.redact,
            environment=options.cargo_environment,
            fetch=options.published_digest_fetcher,
        ),
    )
    if options.live:
        _run_live_credential_gate(run, planning)
    publish_preflight._run_preflight_checks(
        run.root,
        publish_preflight.PreflightRequest(
            configuration=configuration,
            runner=run.runner,
            skip=options.skip_preflight,
            scope=run.scope,
        ),
    )
    # Auxiliary builds can change manifests and the lockfile.
    refreshed = planning if verifier is None else dc.replace(planning, workspace=None)
    plan = refreshed.plan()
    if verifier is not None and options.cargo_environment is not None:
        publish_digest_run.recheck_plan(
            plan, verifier.expected, options.cargo_environment
        )
    if not options.allow_dirty:
        run.check_working_tree(configuration)
    return _PreparedPublication(
        planning,
        plan,
        verifier,
        PublishLedger(live=options.live, crates=plan.publishable),
    )


def _stage_and_dispatch(run: _PublicationRun, prepared: _PreparedPublication) -> str:
    """Stage, verify the staged registry selection, and dispatch publication."""
    plan, verifier = prepared.plan, prepared.verifier
    configuration = prepared.planning.configuration
    with publish_staging.staged_workspace(
        plan, options=run.options, stage_exclude=configuration.publish.stage_exclude
    ) as staged:
        _apply_strip_patch_strategy(
            staged.staging_root, plan, configuration.publish.strip_patches
        )
        if verifier is not None and run.options.cargo_environment is not None:
            publish_digest_registry.refuse_staged_defaults(
                plan, staged.staging_root, run.options.cargo_environment
            )
        request = publish_pipeline._DispatchRequest(
            plan,
            staged.preparation,
            _execution_options(run.options, verifier, redact=run.redact),
            run.runner,
            prepared.ledger,
        )
        publish_pipeline._dispatch_publication(request)
        plan_message = format_plan(
            plan, strip_patches=configuration.publish.strip_patches
        )
    return publish_digest_report.render_summary(plan_message, staged, verifier)


def _finalize_publication(
    run: _PublicationRun,
    prepared: _PreparedPublication | None,
    error: BaseException | None,
) -> None:
    """Record aborted phases and render the run-owned outcome report."""
    ledger = None if prepared is None else prepared.ledger
    try:
        if ledger is not None and error is not None:
            ledger.abort(error, redact=run.redact)
    except Exception:
        LOGGER.warning(
            "Could not record publish outcome details; the publish result stands",
            exc_info=True,
        )
    verifier = None if prepared is None else prepared.verifier
    if verifier is not None and isinstance(error, PublishPreflightError):
        LOGGER.error("\n".join(publish_digest_report.archive_summary(verifier)))
    report_path = run.options.summary_json
    PublishOutcomeFinalizer(
        plan=None if prepared is None else prepared.plan,
        ledger=ledger,
        live=run.options.live,
        summary_json=None if report_path is None else run.root / report_path,
        error=error,
        redact=run.redact,
    ).emit()


def _publication_scope(
    digest_path: Path | None,
    environment: CargoEnvironment | None,
    *,
    parent: SecretScope | None,
) -> contextlib.AbstractContextManager[SecretScope | None]:
    """Hide the caller's registry tokens from shown messages for a digest run.

    Returns
    -------
    AbstractContextManager[SecretScope | None]
        :func:`~lading.utils.secret_scope.use_secrets` for the known secrets,
        yielding the scope the run's runners extend, or a no-op yielding
        ``None`` when digests are not expected.
    """
    if digest_path is None or environment is None:
        return contextlib.nullcontext()
    return use_secrets(environment.secrets, parent=parent)


def run(
    workspace_root: Path,
    configuration: config_module.LadingConfig | None = None,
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
    """
    given = PublishOptions() if options is None else options
    # The explicit arguments win over the options' own fields.
    effective_options = dc.replace(
        given,
        configuration=configuration or given.configuration,
        workspace=workspace or given.workspace,
    )
    # Opened before anything is logged or validated: the start log, the option
    # checks and every error leaving this function are inside the scope.
    with (
        _publication_scope(
            effective_options.expect_digests,
            effective_options.cargo_environment,
            parent=effective_options.scope,
        ) as scope,
        protect_scope_logging(scope),
    ):
        return _publish(workspace_root, effective_options, scope)


def _publish(
    workspace_root: Path,
    effective_options: PublishOptions,
    scope: SecretScope | None,
) -> str:
    """Plan, stage, and execute publication; see :func:`run`.

    ``scope`` is the digest run's open secret scope, which its runners extend.

    Returns
    -------
    str
        Human-readable publication plan and staged-workspace summary.
    """
    root = normalize_workspace_root(workspace_root)
    LOGGER.info("Starting publish workflow for workspace %s", root)
    environment = effective_options.cargo_environment
    home = None if environment is None else environment.command_home
    run = _PublicationRun(
        root,
        effective_options,
        publish_execution.command_runner(scope, home, effective_options.command_runner),
        scope,
        home,
    )
    prepared: _PreparedPublication | None = None
    error: BaseException | None = None
    try:
        prepared = _prepare_publication(run)
        rendered = _stage_and_dispatch(run, prepared)
    except BaseException as exc:
        error = exc
        raise
    finally:
        _finalize_publication(run, prepared, error)
    LOGGER.info("Publish workflow completed successfully for workspace %s", root)
    return rendered
