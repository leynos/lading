"""Run the ordered stages of a version bump.

The pipeline is split into a preparation phase and a mutation phase. All
manifest, documentation, README, and lockfile destinations are validated and
their complete contents computed by :func:`_prepare_plan`; only then does
:func:`lading.commands.bump_plan.commit_plan` write anything. Lockfile
regeneration consumes the validated plan instead of rediscovering manifests.
"""

import logging
import typing as typ

from lading.commands import bump_lockfiles, bump_prepare_manifest_rewrites
from lading.commands.bump_cargo_config_overlap import reject_config_write_overlap
from lading.commands.bump_output import LockfileStage
from lading.commands.bump_plan import (
    BumpPlan,
    PlannedWrite,
    WriteCategory,
    changes_from_plan,
    commit_plan,
)
from lading.commands.bump_plan_builder import PlanBuilder
from lading.commands.bump_prepare import (
    prepare_documentation,
    prepare_manifests,
    prepare_readmes,
)

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from pathlib import Path

    from lading.commands.bump_lockfile_bypass import BypassedLockfile
    from lading.commands.bump_lockfile_planning import LockfilePlan
    from lading.commands.bump_manifests import _BumpContext
    from lading.commands.bump_output import BumpChanges

_log = logging.getLogger(__name__)


def _run_pipeline(context: _BumpContext, target_version: str) -> BumpChanges:
    """Prepare, commit, and regenerate, returning the ordered changes."""
    plan = _prepare_plan(context, target_version)
    _reject_config_targets(context, plan)
    stage = _lockfile_stage(context, plan)
    if context.base_options.dry_run:
        bump_prepare_manifest_rewrites.record_application_metrics(
            context, 0.0, failed=False
        )
        return changes_from_plan(
            plan,
            lockfiles=_planned_lockfiles(plan),
            bypassed=_bypassed_lockfiles(plan),
            lockfile_stage=stage,
        )
    _commit_with_metrics(context, plan)
    return changes_from_plan(
        plan,
        lockfiles=_regenerate_plan(context, plan),
        bypassed=_bypassed_lockfiles(plan),
        lockfile_stage=stage,
    )


def _lockfile_stage(context: _BumpContext, plan: BumpPlan) -> LockfileStage:
    """Return what the lockfile stage did, or would do, for ``plan``.

    ``_plan_lockfiles`` yields a plan only when regeneration is enabled and a
    manifest changed, so its presence already answers the question. A dry run
    reports the stage a live run would reach, matching the summary's own
    "would update" wording.

    Returns
    -------
    LockfileStage
        ``DISABLED`` when configuration or a flag turned regeneration off,
        ``SKIPPED`` when it is enabled but no manifest changed, and
        ``REGENERATED`` when destinations exist.
    """
    if context.base_options.rebuild_lockfiles is not True:
        return LockfileStage.DISABLED
    if plan.lockfiles is None:
        return LockfileStage.SKIPPED
    return LockfileStage.REGENERATED


def _reject_config_targets(context: _BumpContext, plan: BumpPlan) -> None:
    """Refuse a plan that would write to a Cargo configuration input.

    The bump never rewrites Cargo configuration, so a plan that targets an
    approved file, or a recorded absent optional include, would change what
    Cargo loads during the run. Lockfile destinations are included too: an
    approved ``.cargo/config.toml`` symlink can resolve to an in-workspace
    ``Cargo.lock`` that regeneration would overwrite after the manifests are
    committed. Rejecting the plan before mutation keeps the trust decision
    sound.
    """
    if context.trust is None:
        return
    targets = [proposal.path.path for proposal in plan.proposals]
    if plan.lockfiles is not None:
        targets.extend(plan.lockfiles.lockfiles)
    reject_config_write_overlap(context.trust, targets)


def _commit_with_metrics(context: _BumpContext, plan: BumpPlan) -> None:
    """Commit the plan, measuring only configured fixture writes."""
    fixture_seconds = 0.0

    def observe_fixture_write(proposal: PlannedWrite, elapsed: float) -> None:
        """Accumulate the time spent writing fixture proposals."""
        nonlocal fixture_seconds
        if WriteCategory.FIXTURE_MANIFEST in proposal.categories:
            fixture_seconds += elapsed

    try:
        commit_plan(plan, on_write=observe_fixture_write)
    except BaseException:
        bump_prepare_manifest_rewrites.record_application_metrics(
            context, fixture_seconds, failed=True
        )
        raise
    bump_prepare_manifest_rewrites.record_application_metrics(
        context, fixture_seconds, failed=False
    )


def _prepare_plan(context: _BumpContext, target_version: str) -> BumpPlan:
    """Validate every target and return the complete write plan."""
    builder = PlanBuilder(root=context.root_path)
    prepare_manifests(context, target_version, builder)
    bump_prepare_manifest_rewrites.prepare_manifest_rewrites(
        context, target_version, builder
    )
    documentation = prepare_documentation(context, target_version, builder)
    prepare_readmes(context, builder)
    lockfiles = _plan_lockfiles(context, builder)
    return builder.build(
        target_version=target_version,
        lockfiles=lockfiles,
        documentation_checked=documentation.checked,
        remaining_references=documentation.remaining,
    )


def _plan_lockfiles(
    context: _BumpContext,
    builder: PlanBuilder,
) -> LockfilePlan | None:
    """Validate lockfile destinations when regeneration is enabled.

    Planning is read-only, so it runs whenever regeneration is enabled: an
    invalid configured manifest must be rejected before any write, even when
    no manifest changes and regeneration will therefore be skipped. The plan
    reaches the commit phase only when a manifest changed.

    Returns
    -------
    LockfilePlan | None
        The validated plan, or ``None`` when regeneration is disabled or no
        manifest changes.
    """
    if context.base_options.rebuild_lockfiles is not True:
        return None
    repository = _lockfile_repository(context)
    plan = repository.plan_lockfiles(
        context.root_path, context.configuration.bump.lockfile_manifests
    )
    if not _plan_changes_manifests(builder):
        return None
    return plan


def _plan_changes_manifests(builder: PlanBuilder) -> bool:
    """Return whether the plan changes a workspace or fixture manifest."""
    return builder.has_changes(WriteCategory.MANIFEST) or builder.has_changes(
        WriteCategory.FIXTURE_MANIFEST
    )


def _planned_lockfiles(plan: BumpPlan) -> tuple[Path, ...]:
    """Return the lockfile destinations a dry run would regenerate."""
    return () if plan.lockfiles is None else plan.lockfiles.lockfiles


def _bypassed_lockfiles(plan: BumpPlan) -> tuple[BypassedLockfile, ...]:
    """Return the discovered lockfiles Cargo does not regenerate."""
    if plan.lockfiles is None:
        return ()
    return plan.lockfiles.bypassed


def _regenerate_plan(
    context: _BumpContext,
    plan: BumpPlan,
) -> tuple[Path, ...]:
    """Regenerate the lockfiles named by the committed plan."""
    if plan.lockfiles is None:
        return ()
    repository = _lockfile_repository(context)
    return repository.regenerate_planned(plan.lockfiles)


def _lockfile_repository(context: _BumpContext) -> bump_lockfiles.LockfileRepository:
    """Return the configured lockfile repository or the cargo adapter."""
    configured = context.base_options.lockfile_repository
    if configured is not None:
        return configured
    return bump_lockfiles.CargoLockfileRepository()
