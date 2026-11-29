"""Build the staging destination and copy the workspace into it.

The copy is the expensive half of staging. This module owns the destination
directory (created or supplied), the :func:`shutil.copytree` call that applies
``publish.stage_exclude``, the warning a live publish gets before losing
``.git``, and the path arithmetic that maps a crate root into the copy.

Removal is the other module's job: :mod:`lading.commands.publish_staging_cleanup`
owns the tracked trees and the signal handler.
"""

import collections.abc as cabc
import logging
import shutil
import tempfile
import typing as typ
from pathlib import Path, PurePosixPath

from lading.commands import staging_lock
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_stage_exclude import _stage_exclude_ignore
from lading.commands.publish_staging_cleanup import (
    remove_staged_tree_or_report,
    track_staging_root,
)
from lading.commands.publish_staging_errors import StagingConfigurationRefusedError
from lading.stage_exclude_policy import match_stage_exclude

if typ.TYPE_CHECKING:
    from lading.commands.publish import PublishOptions
    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)

#: The name every automatically created staging directory begins with.
#: `lading clean` finds leftovers by this prefix, so the two must not drift:
#: a publish that stopped using it would leak trees no clean could find, and a
#: clean that stopped using it would either miss them or reach for something
#: else.
STAGING_PREFIX = "lading-publish-"


class StagingDestination(typ.NamedTuple):
    """Where the staged copy is written and what removal must delete."""

    build_directory: Path
    cleanup_target: Path


def normalize_build_directory(
    workspace_root: Path, build_directory: Path | None
) -> Path:
    """Return a directory suitable for staging workspace artifacts.

    Returns
    -------
    Path
        An existing directory the copy may be written under.

    Raises
    ------
    StagingConfigurationRefusedError
        If the directory would sit inside the workspace root.
    PublishPreparationError
        If the directory cannot be created.
    """
    if build_directory is None:
        created = Path(tempfile.mkdtemp(prefix=STAGING_PREFIX))
        # Claimed the moment it exists, because this is the shape `lading
        # clean` sweeps: an unclaimed tree here is indistinguishable from one
        # an older release abandoned, and `clean --remove` would take it.
        if not staging_lock.claim(created):
            # Said plainly rather than left in a lock-level log line, because
            # the consequence is the caller's: this publish is running in a
            # tree a concurrent `lading clean --remove` is entitled to delete.
            # It is still not grounds to stop. The claim is a courtesy, and a
            # filesystem that will not lock would otherwise make publishing
            # impossible rather than merely unprotected.
            LOGGER.warning(
                "Staging tree %s is unclaimed, so a concurrent `lading clean "
                "--remove` could take it while this publish runs; continuing",
                created,
            )
        return created

    candidate = Path(build_directory).expanduser()
    candidate = candidate.resolve(strict=False)

    workspace_root = workspace_root.resolve(strict=True)
    if candidate.is_relative_to(workspace_root):
        message = "Publish build directory cannot reside within the workspace root"
        raise StagingConfigurationRefusedError(message)

    try:
        candidate.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        message = f"Cannot create publish build directory: {candidate}"
        raise PublishPreparationError(message) from exc
    return candidate


def staging_root_for(workspace_root: Path, build_directory: Path) -> Path:
    """Return where the workspace copy will go, before it is made.

    Knowing this in advance is what lets the cleanup target be registered
    before the copy begins.

    Returns
    -------
    Path
        The staging root :func:`copy_workspace_tree` will create.
    """
    return build_directory / workspace_root.resolve(strict=True).name


def copy_workspace_tree(
    workspace_root: Path,
    build_directory: Path,
    *,
    preserve_symlinks: bool,
    stage_exclude: cabc.Sequence[str] = (),
) -> Path:
    """Copy ``workspace_root`` into ``build_directory`` and return the clone.

    When ``preserve_symlinks`` is :data:`True`, the cloned tree keeps symbolic
    links instead of dereferencing them. This avoids unexpectedly copying large
    directories outside the workspace while still allowing callers to opt into
    dereferencing if required.

    ``stage_exclude`` names entries, relative to the workspace root, that the
    copy leaves out. Directories are pruned rather than walked and discarded,
    which is what makes excluding a large build tree cheap.

    Returns
    -------
    Path
        Root directory of the copied staged workspace.

    Raises
    ------
    StagingConfigurationRefusedError
        If the staging directory would be nested inside the workspace root.
    PublishPreparationError
        If the workspace cannot be copied.
    """
    workspace_root = workspace_root.resolve(strict=True)
    staging_root = build_directory / workspace_root.name
    if staging_root.resolve(strict=False).is_relative_to(workspace_root):
        message = "Publish staging directory cannot be nested inside the workspace root"
        raise StagingConfigurationRefusedError(message)
    try:
        if staging_root.exists():
            shutil.rmtree(staging_root)
        ignore = (
            _stage_exclude_ignore(workspace_root, stage_exclude)
            if stage_exclude
            else None
        )
        shutil.copytree(
            workspace_root,
            staging_root,
            symlinks=preserve_symlinks,
            ignore=ignore,
        )
    except OSError as exc:
        message = f"Cannot copy workspace into staging directory: {staging_root}"
        raise PublishPreparationError(message) from exc
    return staging_root


def warn_if_live_publish_loses_git_selection(
    active_options: PublishOptions, stage_exclude: cabc.Sequence[str]
) -> None:
    """Warn when a live publish stages without the repository's ``.git``.

    A live upload cannot be undone: a yanked version still holds its files.
    Without a checkout, Cargo stops consulting ``.gitignore``, so a file Git
    ignores whose name does not start with a dot can enter the package. The
    warning is the last chance to see that before the copy is made.
    """
    if not active_options.live:
        return
    if match_stage_exclude(PurePosixPath(".git"), stage_exclude) is None:
        return
    LOGGER.warning(
        "Live publish staging excludes .git, so cargo will not apply "
        ".gitignore when selecting package files; a file Git ignores whose "
        "name does not start with a dot can be uploaded. A live upload cannot "
        "be undone. Set publish.stage_exclude = [] to keep Git-aware selection "
        "when the workspace root contains a .git directory; a nested workspace "
        "never receives a parent repository's .git."
    )


def begin_staging(
    plan: PublishPlan,
    active_options: PublishOptions,
    stage_exclude: cabc.Sequence[str],
) -> StagingDestination:
    """Log the effective exclusions and register the clean-up target.

    Returns
    -------
    StagingDestination
        The directory the copy goes under and the path whose removal cleans
        it up.
    """
    warn_if_live_publish_loses_git_selection(active_options, stage_exclude)
    # Recorded because the effective list decides what the staged tree holds,
    # and it may come from the default, `lading.toml`, or a programmatic
    # caller. Without this, a file missing from staging has no visible cause.
    LOGGER.info("Staging workspace with stage_exclude=%s", tuple(stage_exclude))
    build_directory = normalize_build_directory(
        plan.workspace_root, active_options.build_directory
    )
    LOGGER.info(
        "Preparing staged workspace for publication under %s",
        build_directory,
    )
    # An automatically created build directory is ours entirely, so it goes.
    # A caller-supplied one may hold their files, so only the copy goes.
    cleanup_target = (
        build_directory
        if active_options.build_directory is None
        else staging_root_for(plan.workspace_root, build_directory)
    )
    # Tracked before the copy starts, not after it finishes. Copying a
    # workspace takes minutes, and a SIGTERM arriving inside that window is
    # exactly what issue #269 is about; a target registered afterwards would
    # leave the partial tree behind.
    if active_options.cleanup:
        track_staging_root(cleanup_target)
    return StagingDestination(build_directory, cleanup_target)


def copy_staged_workspace(
    plan: PublishPlan,
    active_options: PublishOptions,
    destination: StagingDestination,
    stage_exclude: cabc.Sequence[str],
) -> Path:
    """Copy the workspace, removing a partial tree when the copy fails.

    Returns
    -------
    Path
        Root directory of the copied staged workspace.
    """
    try:
        return copy_workspace_tree(
            plan.workspace_root,
            destination.build_directory,
            preserve_symlinks=active_options.preserve_symlinks,
            stage_exclude=stage_exclude,
        )
    except BaseException:
        # Staging failed part way through, so no caller will ever be handed a
        # block to leave. Whatever was written goes now.
        if active_options.cleanup:
            remove_staged_tree_or_report(destination.cleanup_target)
        raise


def resolve_staged_crate_root(
    crate: WorkspaceCrate,
    plan: PublishPlan,
    staging_root: Path,
) -> Path:
    """Return the staged crate root, ensuring it resides within the workspace.

    Returns
    -------
    Path
        The crate root inside the staged copy.

    Raises
    ------
    PublishPreparationError
        If the crate root is outside the workspace, or missing from the copy.
    """
    try:
        relative_root = crate.root_path.relative_to(plan.workspace_root)
    except ValueError as exc:  # pragma: no cover - defensive guard
        message = (
            f"Crate {crate.name!r} root {crate.root_path} is outside workspace "
            f"{plan.workspace_root}"
        )
        raise PublishPreparationError(message) from exc

    staged_root = staging_root / relative_root
    if not staged_root.exists():
        message = f"Staged crate root not found for {crate.name!r}: {staged_root}"
        raise PublishPreparationError(message)

    return staged_root
