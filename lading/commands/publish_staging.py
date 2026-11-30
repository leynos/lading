"""Prepare an isolated workspace tree for publication.

The public entry points live here: :func:`staged_workspace` stages a copy and
removes it when its block ends, and :func:`prepare_workspace` stages a copy and
removes it at process exit. Both validate ``publish.stage_exclude`` before any
directory exists, run the copy through
:mod:`lading.commands.publish_staging_tree`, and report one classified outcome
through :mod:`lading.commands.publish_staging_telemetry`.

Removal, including the ``SIGTERM`` handler that no ``atexit`` hook can reach,
belongs to :mod:`lading.commands.publish_staging_cleanup`. The return types and
their summary formatting belong to
:mod:`lading.commands.publish_staging_types`; the names are re-exported here so
callers keep one import.

Examples
--------
Staging copies an entire workspace, so this is shown rather than executed: a
runnable example here would leave a staged tree behind on every test run.

.. code-block:: python

    with staged_workspace(plan, options=options) as staged:
        staged.staging_root.is_dir()
    staged.removed
"""

import atexit
import collections.abc as cabc
import contextlib
import logging
import typing as typ
from pathlib import Path

from lading.commands import staging_lock
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_stage_exclude import (
    StageExcludeInspectionError,
    _validate_stage_exclude,
)
from lading.commands.publish_staging_cleanup import (
    install_termination_cleanup as install_termination_cleanup,
)
from lading.commands.publish_staging_cleanup import (
    remove_staged_tree_or_report,
)
from lading.commands.publish_staging_errors import (
    StagingConfigurationRefusedError as StagingConfigurationRefusedError,
)
from lading.commands.publish_staging_telemetry import (
    DEFAULT_STAGING_TELEMETRY,
    StagingTelemetry,
    attempt_start,
    record_attempt,
)
from lading.commands.publish_staging_tree import (
    STAGING_PREFIX as STAGING_PREFIX,
)
from lading.commands.publish_staging_tree import (
    begin_staging,
    copy_staged_workspace,
)
from lading.commands.publish_staging_types import (
    PublishPreparation as PublishPreparation,
)
from lading.commands.publish_staging_types import (
    StagedWorkspace as StagedWorkspace,
)
from lading.config import DEFAULT_STAGE_EXCLUDE
from lading.stage_exclude_policy import StageExcludeError, normalize_stage_exclude

if typ.TYPE_CHECKING:
    from lading.commands.publish import PublishOptions
    from lading.commands.publish_plan import PublishPlan

LOGGER = logging.getLogger(__name__)

__all__ = [
    "STAGING_PREFIX",
    "PublishPreparation",
    "StagedWorkspace",
    "install_termination_cleanup",
    "prepare_workspace",
    "staged_workspace",
]


def _active_stage_options(options: PublishOptions | None) -> PublishOptions:
    """Return ``options``, or a fresh default when the caller passed none."""
    if options is None:
        from lading.commands.publish import PublishOptions

        return PublishOptions()
    return options


def _normalize_stage_exclude(
    stage_exclude: cabc.Sequence[str],
) -> tuple[str, ...]:
    """Apply the spelling rules, reporting failures as staging errors.

    Callers of :func:`staged_workspace` and :func:`prepare_workspace` never
    pass through ``lading.toml``, so the rules are applied here too. Otherwise
    a spelling such as ``target/`` would match nothing and the copy would
    silently keep the tree the caller asked to omit.

    Returns
    -------
    tuple[str, ...]
        The patterns, each with one trailing slash removed.

    Raises
    ------
    PublishPreparationError
        If a pattern cannot describe a workspace path.
    """
    try:
        return normalize_stage_exclude(stage_exclude)
    except StageExcludeError as exc:
        raise PublishPreparationError(str(exc)) from exc


def _validated_stage_exclude(
    plan: PublishPlan,
    active_options: PublishOptions,
    stage_exclude: cabc.Sequence[str],
) -> tuple[str, ...]:
    """Normalize and check exclusions before any staging directory exists."""
    # A caller's unusable spelling should fail as cheaply as a
    # manifest-removing one, and neither should wait for tens of gigabytes to
    # be copied before it is reported.
    try:
        normalized = _normalize_stage_exclude(stage_exclude)
        _validate_stage_exclude(
            plan, normalized, preserve_symlinks=active_options.preserve_symlinks
        )
    except StageExcludeInspectionError:
        # An unreadable workspace is not a configuration the caller can fix,
        # so it keeps its own outcome instead of becoming "rejected".
        raise
    except PublishPreparationError as error:
        # A refused pattern is the caller's configuration, not a copy
        # failure; marking it keeps the recorded outcome honest.
        raise StagingConfigurationRefusedError(str(error)) from error
    return normalized


def _stage(
    plan: PublishPlan,
    options: PublishOptions | None,
    *,
    stage_exclude: cabc.Sequence[str] = DEFAULT_STAGE_EXCLUDE,
) -> tuple[PublishPreparation, Path, bool]:
    """Validate the exclusions, copy the workspace, and return the result.

    This function performs no telemetry. Callers that need the duration and
    outcome recorded use :func:`_recorded_stage`, which classifies whatever
    this function returns or raises.

    Parameters
    ----------
    plan : PublishPlan
        The publication to stage.
    options : PublishOptions | None
        Staging options, or :data:`None` for the defaults.
    stage_exclude : cabc.Sequence[str]
        Workspace-relative entries the copy leaves out.

    Returns
    -------
    tuple[PublishPreparation, Path, bool]
        The staged workspace, the path whose removal cleans it up, and whether
        cleanup was requested. An unusable exclusion, an unreadable workspace
        or a failed copy raises :class:`PublishPreparationError`, which
        :func:`_recorded_stage` classifies.
    """
    active_options = _active_stage_options(options)
    stage_exclude = _validated_stage_exclude(plan, active_options, stage_exclude)
    destination = begin_staging(plan, active_options, stage_exclude)
    staging_root = copy_staged_workspace(
        plan, active_options, destination, stage_exclude
    )
    LOGGER.info("Staged workspace created at %s", staging_root)
    LOGGER.info("Workspace README staging skipped; handled by lading bump")
    if not active_options.cleanup:
        LOGGER.info(
            "Retaining staged workspace at %s; remove it when you are done",
            destination.cleanup_target,
        )
    return (
        PublishPreparation(staging_root=staging_root),
        destination.cleanup_target,
        active_options.cleanup,
    )


def _recorded_stage(
    plan: PublishPlan,
    options: PublishOptions | None,
    *,
    stage_exclude: cabc.Sequence[str] = DEFAULT_STAGE_EXCLUDE,
    telemetry: StagingTelemetry = DEFAULT_STAGING_TELEMETRY,
) -> tuple[PublishPreparation, Path, bool]:
    """Run :func:`_stage` and record its duration and classified outcome.

    The classification lives here rather than in the copy itself: an
    unreadable workspace is counted apart from a refused pattern, and both
    apart from a copy that failed for another reason. The wrapped call's
    failures propagate unchanged.

    Parameters
    ----------
    plan : PublishPlan
        The publication to stage.
    options : PublishOptions | None
        Staging options, or :data:`None` for the defaults.
    stage_exclude : cabc.Sequence[str]
        Workspace-relative entries the copy leaves out.
    telemetry : StagingTelemetry
        Clock and recorder for the attempt. Defaults to wall time and the
        process metric summary.

    Returns
    -------
    tuple[PublishPreparation, Path, bool]
        The staged workspace, the path whose removal cleans it up, and whether
        cleanup was requested.

    Raises
    ------
    StageExcludeInspectionError
        If the workspace cannot be read while checking an exclusion; counted
        as ``inspection_failed``.
    StagingConfigurationRefusedError
        If an exclusion or the staging path is refused; counted as
        ``rejected``.
    """
    started_at = attempt_start(telemetry)
    outcome = "failed"
    try:
        result = _stage(plan, options, stage_exclude=stage_exclude)
    except StageExcludeInspectionError:
        # The pattern may be sound and the workspace unreadable, so this is
        # counted apart from a refused pattern and from a failed copy.
        outcome = "inspection_failed"
        raise
    except StagingConfigurationRefusedError:
        # A refused exclusion or unsafe staging path has its own remedy, so
        # it is counted apart from a copy that failed.
        outcome = "rejected"
        raise
    else:
        outcome = "success"
        return result
    finally:
        record_attempt(telemetry, outcome, started_at)


@contextlib.contextmanager
def staged_workspace(
    plan: PublishPlan,
    *,
    options: PublishOptions | None = None,
    stage_exclude: cabc.Sequence[str] = DEFAULT_STAGE_EXCLUDE,
    telemetry: StagingTelemetry = DEFAULT_STAGING_TELEMETRY,
) -> cabc.Generator[StagedWorkspace]:
    """Stage a workspace copy and remove it when the block ends.

    This is the form callers should prefer. The removal runs on success, on an
    exception, and on ``KeyboardInterrupt``, so an interrupted publish does not
    leave tens of gigabytes behind (issue #269).

    Parameters
    ----------
    plan:
        Publication plan containing the workspace root.
    options:
        Staging options. Defaults to :class:`PublishOptions` values.
    stage_exclude:
        Workspace-relative entries the copy leaves out. Defaults to
        :data:`~lading.config.DEFAULT_STAGE_EXCLUDE`.
    telemetry:
        Clock and recorder for the attempt. Defaults to wall time and the
        process metric summary.

    Yields
    ------
    StagedWorkspace
        The staged workspace location, valid until the block exits, and the
        removal outcome once it has.
    """
    # `_stage` has already registered the target, from before it began
    # copying, so there is nothing to add here.
    preparation, cleanup_target, cleanup = _recorded_stage(
        plan, options, stage_exclude=stage_exclude, telemetry=telemetry
    )
    staged = StagedWorkspace(preparation=preparation)
    try:
        yield staged
    finally:
        if cleanup:
            # Reported rather than raised: an exception here would replace
            # whatever the block was already propagating, including the
            # publish failure the caller needs to see.
            staged.removed = remove_staged_tree_or_report(cleanup_target)
        else:
            # The tree stays, but the claim does not. It says a publish is
            # using the tree, and this one has finished; holding it would
            # keep a file descriptor open for the life of a long-running
            # caller and make `lading clean --remove` skip a tree nothing is
            # reading.
            staging_lock.release(cleanup_target)


def prepare_workspace(
    plan: PublishPlan,
    *,
    options: PublishOptions | None = None,
    stage_exclude: cabc.Sequence[str] = DEFAULT_STAGE_EXCLUDE,
    telemetry: StagingTelemetry = DEFAULT_STAGING_TELEMETRY,
) -> PublishPreparation:
    """Stage a workspace copy for publishing, removing it at process exit.

    Prefer :func:`staged_workspace`, whose removal is bounded by a block rather
    than by the lifetime of the process. This form remains for callers that
    cannot express that scope; its cleanup runs from ``atexit``, which a
    terminated process never reaches.

    Parameters
    ----------
    plan:
        Publication plan containing the workspace root.
    options:
        Staging options. Defaults to :class:`PublishOptions` values.
    stage_exclude:
        Workspace-relative entries the copy leaves out. Defaults to
        :data:`~lading.config.DEFAULT_STAGE_EXCLUDE`.
    telemetry:
        Clock and recorder for the attempt. Defaults to wall time and the
        process metric summary.

    Returns
    -------
    PublishPreparation
        The staged workspace location.
    """
    # Registered by `_stage`; this form adds only the exit hook.
    preparation, cleanup_target, cleanup = _recorded_stage(
        plan, options, stage_exclude=stage_exclude, telemetry=telemetry
    )
    if cleanup:
        atexit.register(remove_staged_tree_or_report, cleanup_target)
    return preparation
