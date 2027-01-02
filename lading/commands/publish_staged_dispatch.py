"""Stage a prepared publication and dispatch it.

:func:`stage_and_dispatch` copies the workspace, rewrites the staged
manifests, repeats the registry guard from the staged paths, then publishes or
records digests, and renders the run's summary.
"""

import dataclasses as dc
import os
import typing as typ

from lading.commands import (
    publish_digest_record,
    publish_digest_report,
    publish_digest_run,
    publish_pipeline,
    publish_staged_readme,
    publish_staging,
)
from lading.commands.publish_manifest import _apply_strip_patch_strategy
from lading.commands.publish_metrics import collect_publish_metrics
from lading.commands.publish_plan import format_plan
from lading.commands.publish_target_dir import private_output

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading import config as config_module
    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_digest_record import RecordedDigests
    from lading.commands.publish_metrics import PublishMetrics
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_run_state import (
        PreparedPublication,
        PublicationRun,
    )
    from lading.commands.publish_staging import StagedWorkspace


def _execution_options(
    run: PublicationRun,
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
        record_digests=publish_digest_record.record_path(options, run.root),
        redact=run.redact,
        measurements=measurements,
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


def _render_result(
    run: PublicationRun,
    prepared: PreparedPublication,
    staged: StagedWorkspace,
    recorded: RecordedDigests | None,
) -> str:
    """Render the redacted summary of a dispatched publication."""
    plan_message = format_plan(
        prepared.plan,
        strip_patches=prepared.configuration.publish.strip_patches,
    )
    return run.redact(
        publish_digest_report.render_summary(
            plan_message, staged, prepared.verifier, recorded
        )
    )


def stage_and_dispatch(run: PublicationRun, prepared: PreparedPublication) -> str:
    """Stage, verify the staged registry selection, and dispatch publication.

    Parameters
    ----------
    run : PublicationRun
        The stable inputs of this run.
    prepared : PreparedPublication
        The plan, configuration, verifier and ledger that preparation produced.

    Returns
    -------
    str
        The redacted summary of the plan, the staging and any recorded digests.
    """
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
        recorded = publish_digest_record.dispatch(request)
    return _render_result(run, prepared, staged, recorded)
