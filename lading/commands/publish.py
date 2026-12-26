"""Coordinate the CLI's ``lading publish`` workflow through ``run``.

Validate inputs with ``publish_options`` and plan through ``publish_planning``.
Use ``publish_digest_run`` for the registry and digest checks of a digest run.
After refreshing the plan, ``publish_staging`` copies the workspace for
``publish_pipeline``, using ``publish_execution`` and ``publish_archive_check``,
or for ``publish_digest_record`` when only recording digests.
"""

import dataclasses as dc
import logging
import os
import tempfile
import typing as typ
from pathlib import Path

from lading.commands import (
    publish_credentials,
    publish_digest_files,
    publish_digest_record,
    publish_digest_report,
    publish_digest_run,
    publish_execution,
    publish_pipeline,
    publish_preflight,
    publish_provenance,
    publish_staged_readme,
    publish_staging,
    publish_worktree,
)
from lading.commands.publish_errors import (
    PublishPreflightError as PublishPreflightError,
)
from lading.commands.publish_manifest import _apply_strip_patch_strategy
from lading.commands.publish_metrics import collect_publish_metrics
from lading.commands.publish_options import PublishOptions as PublishOptions
from lading.commands.publish_options import validate_publication_options
from lading.commands.publish_outcome_finalizer import PublishOutcomeFinalizer
from lading.commands.publish_outcomes import PublishLedger
from lading.commands.publish_plan import PublishPlan as PublishPlan
from lading.commands.publish_plan import PublishPlanError as PublishPlanError
from lading.commands.publish_plan import format_plan
from lading.commands.publish_plan import plan_publication as plan_publication
from lading.commands.publish_planning import (
    PublicationPlanning,
    load_publication_configuration,
)
from lading.commands.publish_provenance_manifest import (
    CargoManifestVersionSource,
)
from lading.commands.publish_provenance_repository import (
    CargoReleaseProvenanceRepository,
)
from lading.commands.publish_target_dir import private_output
from lading.utils.log_redaction import protect_process_logging
from lading.utils.path import normalize_workspace_root

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading import config as config_module
    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_metrics import PublishMetrics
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


def _execution_options(
    run: _PublicationRun,
    verifier: ArchiveVerifier | None,
    measurements: PublishMetrics,
    archive_output: Path | None,
) -> publish_pipeline._PublishExecutionOptions:
    """Translate the public options into the pipeline's execution flags."""
    options = run.options
    return publish_pipeline._PublishExecutionOptions(
        live=options.live,
        allow_dirty=options.allow_dirty,
        allow_unpublished_workspace_deps=options.allow_unpublished_workspace_deps,
        sccache_stats=options.sccache_stats,
        sccache_stats_json=options.sccache_stats_json,
        environ=os.environ,
        locked=options.digest_path is not None,
        verifier=verifier,
        archive_output=archive_output,
        record_digests=(
            None
            if options.record_digests is None
            else run.root / options.record_digests
        ),
        redact=run.redact,
        measurements=measurements,
    )


@dc.dataclass(frozen=True, slots=True)
class _ProvenanceRequest:
    """Bundle the release-provenance inputs this publish run was configured with."""

    options: PublishOptions
    configuration: config_module.LadingConfig
    runner: CommandRunner | None
    workspace: WorkspaceGraph | None


@dc.dataclass(frozen=True, slots=True)
class _ProvenanceEvidence:
    """What a successful release-provenance check proved for this run."""

    release: publish_provenance.VerifiedRelease
    repository: CargoReleaseProvenanceRepository


def _provenance_runner(request: _ProvenanceRequest) -> CommandRunner:
    """Return the runner the provenance adapter owns.

    The adapter translates a failed Git probe into
    :class:`GitOperationalError` so the provenance stage can report it with its
    own diagnostic. The publish pipeline's ``invoke`` maps timeouts and drain
    failures onto :class:`PublishPreflightError` first, which would hide that
    boundary, so an injected runner is used as-is and the production runner is
    bound here rather than borrowed from the pipeline.

    Returns
    -------
    CommandRunner
        The injected runner, or the production subprocess runner.
    """
    if request.runner is not None:
        return request.runner
    from lading.runtime import subprocess_runner

    return subprocess_runner


def _verify_provenance(
    workspace_root: Path, request: _ProvenanceRequest
) -> _ProvenanceEvidence | None:
    """Verify release provenance when enabled, without reading the workspace.

    No workspace graph is loaded here. ``cargo metadata`` can rewrite a stale
    ``Cargo.lock``, so loading before the pre-flight would weaken the lockfile
    freshness guard; the advisory crate-version check therefore runs once the
    graph is loaded after the pre-flight. The tag checks are independent of
    ``--skip-preflight``: skipping the compilation-heavy pre-flight must not
    disable a publication-correctness guard.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the Cargo workspace being published.
    request : _ProvenanceRequest
        The options, configuration, runner and optional graph supplied to this
        publish run.

    Returns
    -------
    _ProvenanceEvidence | None
        The verified release and the port when the live check ran, or
        :data:`None` when it was disabled or not applicable.
    """
    options = request.options
    decision = publish_provenance.resolve_provenance(
        override=options.require_tag,
        configured=request.configuration.publish.provenance.require_tag,
    )
    if not decision.enabled:
        return None
    if not options.live:
        LOGGER.info(
            "Release provenance: %s enabled the check, but a dry run publishes "
            "nothing, so it was not run.",
            decision.description,
        )
        return None
    repository = CargoReleaseProvenanceRepository(
        runner=_provenance_runner(request), workspace_root=workspace_root
    )
    release = publish_provenance.verify_release_provenance(
        workspace_root,
        request.configuration,
        version_source=CargoManifestVersionSource(workspace_root),
        repository=repository,
    )
    return _ProvenanceEvidence(release=release, repository=repository)


def _verify_crate_versions(
    evidence: _ProvenanceEvidence | None,
    workspace: WorkspaceGraph,
    configuration: config_module.LadingConfig,
) -> None:
    """Run the advisory crate-version check when provenance ran."""
    if evidence is None:
        return
    publish_provenance.verify_crate_versions(
        workspace, configuration, evidence.release.version
    )


def _confirm_verified_head(evidence: _ProvenanceEvidence | None) -> None:
    """Refuse a moved ``HEAD`` immediately before staging copies the tree."""
    if evidence is None:
        return
    publish_provenance.confirm_verified_head(
        evidence.repository, evidence.release.head_oid
    )


@dc.dataclass(frozen=True, slots=True)
class _PreparedPublication:
    """The plan, configuration, verifier, ledger and provenance of one run."""

    configuration: config_module.LadingConfig
    plan: PublishPlan
    verifier: ArchiveVerifier | None
    ledger: PublishLedger
    provenance: _ProvenanceEvidence | None = None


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


def _run_live_credential_gate(
    run: _PublicationRun,
    configuration: config_module.LadingConfig,
    graph: WorkspaceGraph,
) -> None:
    """Check the live registry before any pre-flight builds."""
    parent = (
        Path(tempfile.gettempdir())
        if run.options.build_directory is None
        else Path(run.options.build_directory).expanduser().resolve(strict=False)
    )
    publish_credentials.ensure_publish_credentials(
        workspace_root=run.root,
        configuration=configuration,
        workspace=graph,
        options=publish_credentials.CredentialCheckOptions(
            environ=os.environ, staging_parent=parent
        ),
    )


def _validated_configuration(run: _PublicationRun) -> config_module.LadingConfig:
    """Validate options and guard the source before pre-flight can modify it."""
    options = run.options
    validate_publication_options(options, logger=LOGGER)
    configuration = load_publication_configuration(options.configuration, run.root)
    if options.live and options.allow_dirty:
        LOGGER.warning(_DIRTY_LIVE_PUBLISH_WARNING)
    if not options.allow_dirty:
        run.check_working_tree(configuration)
    return configuration


def _check_initial_digests(
    run: _PublicationRun, planning: PublicationPlanning
) -> tuple[ArchiveVerifier | None, WorkspaceGraph | None]:
    """Read expectations first, then validate them against the initial plan.

    A recording run has no expectations, but refuses an unsupported registry
    just as early.

    Returns
    -------
    tuple[ArchiveVerifier | None, WorkspaceGraph | None]
        The verifier for a checked run and the graph discovered, if any.
    """
    options = run.options
    path, environment = options.digest_path, options.cargo_environment
    if path is None or environment is None:
        return None, None
    if options.record_digests is not None:
        graph = options.workspace or planning.discover_workspace()
        publish_digest_run.check_recording_plan(planning.plan_from(graph), environment)
        return None, graph
    expected = publish_digest_files.load_expected_digests(
        run.root / path, redact=run.redact
    )
    graph = options.workspace or planning.discover_workspace()
    plan = planning.plan_from(graph)
    verifier = publish_digest_run.check_and_create_verifier(
        plan, expected, environment, options.published_digest_fetcher
    )
    return verifier, graph


def _refreshed_workspace(
    run: _PublicationRun,
    planning: PublicationPlanning,
    *,
    is_checked: bool,
    has_provenance: bool,
) -> WorkspaceGraph:
    """Return the graph to plan from once the pre-flight has run.

    A caller-supplied graph predates the pre-flight, so it is kept only when
    neither digest expectations nor release provenance need the manifests as
    they are now. Provenance discovers through the injected runner when one
    was supplied: ``load_workspace`` otherwise reads the ambient runner, and
    the ``cargo metadata`` probe would bypass the runner every other command
    uses. A run without provenance keeps the discovery runner it always had.

    Returns
    -------
    WorkspaceGraph
        The supplied graph, or one discovered after the pre-flight.
    """
    is_fresh_graph_required = is_checked or has_provenance
    supplied = None if is_fresh_graph_required else run.options.workspace
    if supplied is not None:
        return supplied
    if has_provenance and planning.runner is None:
        # ``None`` keeps the ambient runner, exactly as an absent injection did.
        planning = dc.replace(planning, runner=run.options.command_runner)
    return planning.discover_workspace()


def _preflight_and_refresh_plan(
    run: _PublicationRun,
    planning: PublicationPlanning,
    verifier: ArchiveVerifier | None,
    provenance: _ProvenanceEvidence | None,
) -> PublishPlan:
    """Run pre-flight and require a fresh checked plan to match expectations."""
    options = run.options
    publish_preflight._run_preflight_checks(
        run.root,
        publish_preflight.PreflightRequest(
            configuration=planning.configuration,
            runner=run.runner,
            skip=options.skip_preflight,
            scope=run.scope,
        ),
    )
    # Auxiliary builds can change manifests and the lockfile. When provenance
    # ran, the graph is discovered here rather than reused: ``cargo metadata``
    # can rewrite a stale ``Cargo.lock``, and the plan must come from the state
    # staging will copy.
    graph = _refreshed_workspace(
        run,
        planning,
        is_checked=options.digest_path is not None,
        has_provenance=provenance is not None,
    )
    _verify_crate_versions(provenance, graph, planning.configuration)
    plan = planning.plan_from(graph)
    if verifier is not None and options.cargo_environment is not None:
        publish_digest_run.recheck_plan(
            plan, verifier.expected, options.cargo_environment
        )
    if options.record_digests is not None and options.cargo_environment is not None:
        publish_digest_run.check_recording_plan(plan, options.cargo_environment)
    # Both guards run as late as possible: the pre-flight and planning have
    # run, and staging is about to copy the working tree. A dirty tree would
    # publish uncommitted source, and a moved HEAD would publish a commit the
    # provenance check never proved.
    if not options.allow_dirty:
        run.check_working_tree(planning.configuration)
    _confirm_verified_head(provenance)
    return plan


def _prepare_publication(run: _PublicationRun) -> _PreparedPublication:
    """Prepare a publishable plan and its outcome ledger."""
    configuration = _validated_configuration(run)
    options = run.options
    planning = PublicationPlanning(
        configuration,
        run.root,
        locked=options.digest_path is not None,
        runner=publish_execution.discovery_runner(
            run.scope, run.cargo_home, options.command_runner
        ),
        redact=run.redact,
    )
    verifier, checked_graph = _check_initial_digests(run, planning)
    if options.live:
        initial_graph = (
            checked_graph or options.workspace or planning.discover_workspace()
        )
        _run_live_credential_gate(run, configuration, initial_graph)
    # The tag-side checks read no graph and run before the pre-flight, so a
    # release that is not identified publicly costs nothing to refuse.
    provenance = _verify_provenance(
        run.root,
        _ProvenanceRequest(
            options=options,
            configuration=configuration,
            runner=options.command_runner,
            workspace=options.workspace,
        ),
    )
    plan = _preflight_and_refresh_plan(run, planning, verifier, provenance)
    return _PreparedPublication(
        configuration,
        plan,
        verifier,
        PublishLedger(live=run.options.live, crates=plan.publishable),
        provenance,
    )


def _prepare_staged_manifests(
    staging_root: Path,
    plan: PublishPlan,
    execution: publish_pipeline._PublishExecutionOptions,
    strip_patches: config_module.StripPatchesSetting,
) -> publish_pipeline._PublishExecutionOptions:
    """Rewrite the staged manifests and return the flags Cargo then needs."""
    _apply_strip_patch_strategy(staging_root, plan, strip_patches)
    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)
    if publish_staged_readme.requires_allow_dirty(staging_root, rewritten):
        return dc.replace(execution, allow_dirty=True)
    return execution


def _dispatch(request: publish_pipeline._DispatchRequest) -> tuple[str, ...]:
    """Record digests when asked, otherwise run the publication pipeline.

    Returns
    -------
    tuple[str, ...]
        The recorded-digest summary lines, empty when publishing.
    """
    if request.options.record_digests is not None:
        return publish_digest_record.package_and_record(request)
    publish_pipeline._dispatch_publication(request)
    return ()


def _stage_and_dispatch(run: _PublicationRun, prepared: _PreparedPublication) -> str:
    """Stage, verify the staged registry selection, and dispatch publication."""
    plan, verifier = prepared.plan, prepared.verifier
    configuration = prepared.configuration
    with (
        collect_publish_metrics(
            run.redact, deferred=run.scope is not None
        ) as measurements,
        publish_staging.staged_workspace(
            plan, options=run.options, stage_exclude=configuration.publish.stage_exclude
        ) as staged,
        private_output(
            staged.staging_root.parent,
            checked=run.options.digest_path is not None,
            cleanup=run.options.cleanup,
        ) as output,
    ):
        execution = _prepare_staged_manifests(
            staged.staging_root,
            plan,
            _execution_options(run, verifier, measurements, output),
            configuration.publish.strip_patches,
        )
        publish_digest_run.refuse_staged_defaults(
            run.options, plan, staged.staging_root
        )
        request = publish_pipeline._DispatchRequest(
            plan,
            staged.preparation,
            execution,
            run.runner,
            prepared.ledger,
        )
        recorded = _dispatch(request)
        plan_message = format_plan(
            plan, strip_patches=configuration.publish.strip_patches
        )
    return run.redact(
        publish_digest_report.render_summary(plan_message, staged, verifier, recorded)
    )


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
    verifier = prepared.verifier if error is not None and prepared is not None else None
    if verifier is not None and verifier.recorder.outcomes:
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


def run(
    workspace_root: Path,
    configuration: config_module.LadingConfig | None = None,
    workspace: WorkspaceGraph | None = None,
    *,
    options: PublishOptions | None = None,
) -> str:
    """Plan, stage, and execute publication from a workspace root.

    Checked publication guards process-wide logs from Cargo adapters and user
    callbacks. The last checked scope restores hooks Lading still owns.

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
    PublishPreflightError
        Validation, preparation or publication failed. A package mismatch
        stops before uploading that crate. An uploaded-archive mismatch
        reports a failure after Cargo uploaded the version. That upload
        cannot be undone and a corrected upload requires a new version.
    PublishPlanError
        The workspace or configured publish order cannot form a plan.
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
        publish_digest_run.publication_scope(
            effective_options.digest_path,
            effective_options.cargo_environment,
            parent=effective_options.scope,
        ) as scope,
        protect_process_logging(scope),
    ):
        return _publish(workspace_root, effective_options, scope)


def _publish(
    workspace_root: Path,
    effective_options: PublishOptions,
    scope: SecretScope | None,
) -> str:
    """Plan, stage and execute publication in the given scope. See :func:`run`.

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
