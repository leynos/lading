"""Coordinate the CLI's ``lading publish`` workflow through ``run``.

Validate inputs with ``publish_options`` and plan through ``publish_planning``.
Use ``publish_digest_run`` for the registry and digest checks of a digest run,
and ``publish_release_gate`` for release provenance. After refreshing the plan,
``publish_staged_dispatch`` stages the workspace and publishes it, or only
records digests. ``publish_run_state`` holds what the stages share.
"""

import dataclasses as dc
import logging
import os
import tempfile
import typing as typ
from pathlib import Path

from lading.commands import (
    publish_credentials,
    publish_digest_report,
    publish_digest_run,
    publish_execution,
    publish_preflight,
    publish_release_gate,
    publish_staged_dispatch,
)
from lading.commands.publish_errors import (
    PublishPreflightError as PublishPreflightError,
)
from lading.commands.publish_options import PublishOptions as PublishOptions
from lading.commands.publish_options import validate_publication_options
from lading.commands.publish_outcome_finalizer import PublishOutcomeFinalizer
from lading.commands.publish_outcomes import PublishLedger
from lading.commands.publish_plan import (
    PublishPlan as PublishPlan,  # ruff: ignore[typing-only-first-party-import] -- public re-export
)
from lading.commands.publish_plan import PublishPlanError as PublishPlanError
from lading.commands.publish_plan import plan_publication as plan_publication
from lading.commands.publish_planning import (
    PublicationPlanning,
    load_publication_configuration,
)
from lading.commands.publish_run_state import (
    PreparedPublication,
    PublicationRun,
    check_working_tree,
)
from lading.utils.log_redaction import protect_process_logging
from lading.utils.path import normalize_workspace_root

if typ.TYPE_CHECKING:
    from lading import config as config_module
    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.utils.secret_scope import SecretScope
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)

_DIRTY_LIVE_PUBLISH_WARNING = (
    "Live publish is allowed from a dirty working tree; Lading skips the "
    "working-tree check and passes --allow-dirty to cargo. Uploaded crate "
    "versions may not match any commit or tag."
)


def _run_live_credential_gate(
    run: PublicationRun,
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


def _validated_configuration(run: PublicationRun) -> config_module.LadingConfig:
    """Validate options and guard the source before pre-flight can modify it."""
    options = run.options
    validate_publication_options(options, logger=LOGGER)
    configuration = load_publication_configuration(options.configuration, run.root)
    if options.live and options.allow_dirty:
        LOGGER.warning(_DIRTY_LIVE_PUBLISH_WARNING)
    if not options.allow_dirty:
        check_working_tree(run.root, run.runner, configuration)
    return configuration


def _refreshed_workspace(
    run: PublicationRun,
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
    run: PublicationRun,
    planning: PublicationPlanning,
    verifier: ArchiveVerifier | None,
    provenance: publish_release_gate.ProvenanceEvidence | None,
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
    publish_release_gate.verify_crate_versions(
        provenance, graph, planning.configuration
    )
    plan = planning.plan_from(graph)
    publish_digest_run.recheck_digest_run(options, plan, verifier)
    # Both guards run as late as possible: the pre-flight and planning have
    # run, and staging is about to copy the working tree. A dirty tree would
    # publish uncommitted source, and a moved HEAD would publish a commit the
    # provenance check never proved.
    if not options.allow_dirty:
        check_working_tree(run.root, run.runner, planning.configuration)
    publish_release_gate.confirm_verified_head(provenance)
    return plan


def _prepare_publication(run: PublicationRun) -> PreparedPublication:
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
    verifier, checked_graph = publish_digest_run.begin_digest_run(
        options, planning, redact=run.redact
    )
    if options.live:
        initial_graph = (
            checked_graph or options.workspace or planning.discover_workspace()
        )
        _run_live_credential_gate(run, configuration, initial_graph)
    # The tag-side checks read no graph and run before the pre-flight, so a
    # release that is not identified publicly costs nothing to refuse.
    provenance = publish_release_gate.verify_provenance(
        run.root,
        publish_release_gate.ProvenanceRequest(
            options=options,
            configuration=configuration,
            runner=options.command_runner,
            workspace=options.workspace,
        ),
    )
    plan = _preflight_and_refresh_plan(run, planning, verifier, provenance)
    return PreparedPublication(
        configuration,
        plan,
        verifier,
        PublishLedger(live=run.options.live, crates=plan.publishable),
    )


def _finalize_publication(
    run: PublicationRun,
    prepared: PreparedPublication | None,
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
    run = PublicationRun(
        root,
        effective_options,
        publish_execution.command_runner(scope, home, effective_options.command_runner),
        scope,
        home,
    )
    prepared: PreparedPublication | None = None
    error: BaseException | None = None
    try:
        prepared = _prepare_publication(run)
        rendered = publish_staged_dispatch.stage_and_dispatch(run, prepared)
    except BaseException as exc:
        error = exc
        raise
    finally:
        _finalize_publication(run, prepared, error)
    LOGGER.info("Publish workflow completed successfully for workspace %s", root)
    return rendered
