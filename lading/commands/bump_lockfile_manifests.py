"""Merge configured and git-discovered manifests for lockfile regeneration.

This module combines configured manifest paths with manifests implied by
git-tracked ``Cargo.lock`` files. Configured entries stay first, discovered
entries follow deterministically, equivalent resolved paths are de-duplicated,
and non-git workspaces retain the configured entries.

Examples
--------
Merge a configured nested manifest with manifests discovered in the workspace:

```python
merge_discovered_manifests(workspace_root, ("fixtures/example/Cargo.toml",))
```
"""

import collections.abc as cabc
import dataclasses as dc
import logging
from pathlib import Path

from lading.commands.lockfile import (
    NotAGitRepositoryError,
    discover_tracked_lockfiles,
)
from lading.runtime import CommandRunner, subprocess_runner

LOGGER = logging.getLogger(__name__)

__all__ = [
    "ManifestCandidate",
    "merge_discovered_manifests",
    "merge_manifest_candidates",
]


@dc.dataclass(frozen=True, slots=True)
class ManifestCandidate:
    """One candidate lockfile manifest and where it came from.

    Attributes
    ----------
    manifest : str
        Workspace-relative POSIX manifest path, spelled as configured when the
        operator named it.
    is_discovered : bool
        ``True`` when git-tracked lockfile discovery contributed the entry.
        Planning reports a discovered member lockfile Cargo bypasses; a
        configured manifest is an explicit request and is never reported.
    """

    manifest: str
    is_discovered: bool


def merge_discovered_manifests(
    workspace_root: Path,
    lockfile_manifests: cabc.Sequence[str],
    *,
    runner: CommandRunner | None = None,
    emit_discovery_observability: bool = True,
) -> tuple[str, ...]:
    """Return configured manifests plus discovered tracked-lockfile manifests.

    Parameters
    ----------
    workspace_root : Path
        Absolute path to the Cargo workspace root.
    lockfile_manifests : Sequence[str]
        Configured manifest paths relative to *workspace_root*.
    runner : CommandRunner or None, optional
        Callable used to invoke ``git``. Defaults to
        :func:`lading.runtime.subprocess_runner` when ``None``.
    emit_discovery_observability : bool, optional
        Whether successful Git discovery records its count and informational
        log. It suppresses success telemetry only; the non-git warning below
        and other discovery errors are always retained.

    Returns
    -------
    tuple[str, ...]
        The configured entries in their original order, followed by
        workspace-relative POSIX manifest paths implied by git-tracked
        ``Cargo.lock`` files (via
        :func:`lading.commands.lockfile.discover_tracked_lockfiles`) in
        sorted order, skipping any manifest already configured under an
        equivalent spelling. In a non-git workspace discovery raises
        :class:`lading.commands.lockfile.NotAGitRepositoryError`, which this
        function catches to return the configured tuple unchanged (issue #79).

    Examples
    --------
    With ``fixtures/minimal/Cargo.lock`` tracked in git:

    ```python
    merge_discovered_manifests(workspace_root, ("crates/ui/Cargo.toml",))
    # ("crates/ui/Cargo.toml", "Cargo.toml", "fixtures/minimal/Cargo.toml")
    ```
    """
    return tuple(
        candidate.manifest
        for candidate in merge_manifest_candidates(
            workspace_root,
            lockfile_manifests,
            runner=runner,
            emit_discovery_observability=emit_discovery_observability,
        )
    )


def merge_manifest_candidates(
    workspace_root: Path,
    lockfile_manifests: cabc.Sequence[str],
    *,
    runner: CommandRunner | None = None,
    emit_discovery_observability: bool = True,
) -> tuple[ManifestCandidate, ...]:
    """Return merged manifests tagged with their origin.

    Parameters
    ----------
    workspace_root : Path
        Absolute path to the Cargo workspace root.
    lockfile_manifests : Sequence[str]
        Configured manifest paths relative to *workspace_root*.
    runner : CommandRunner or None, optional
        Callable used to invoke ``git``. Defaults to
        :func:`lading.runtime.subprocess_runner` when ``None``.
    emit_discovery_observability : bool, optional
        Whether successful Git discovery records its count and log.

    Returns
    -------
    tuple[ManifestCandidate, ...]
        The configured entries first, in their original order and tagged as
        configured, then the discovered entries in sorted order tagged as
        discovered. A manifest configured under any equivalent spelling is not
        repeated as a discovered entry.
    """
    command_runner = subprocess_runner if runner is None else runner
    try:
        discovered = discover_tracked_lockfiles(
            workspace_root,
            command_runner,
            emit_observability=emit_discovery_observability,
        )
    except NotAGitRepositoryError:
        # Skip policy lives at the caller, not in discovery (issue #79): bump
        # still works outside git control, so a non-git workspace contributes
        # no discovered manifests and the configured tuple passes through.
        LOGGER.warning(
            "Skipping tracked-lockfile discovery: %s is not a git repository",
            workspace_root,
        )
        return tuple(
            ManifestCandidate(manifest=manifest, is_discovered=False)
            for manifest in lockfile_manifests
        )
    seen_manifests = {
        (workspace_root / manifest).resolve() for manifest in lockfile_manifests
    }
    merged = [
        ManifestCandidate(manifest=manifest, is_discovered=False)
        for manifest in lockfile_manifests
    ]
    discovered_relative = sorted(
        (lockfile_path.parent / "Cargo.toml").relative_to(workspace_root).as_posix()
        for lockfile_path in discovered
    )
    for relative_manifest in discovered_relative:
        resolved = (workspace_root / relative_manifest).resolve()
        if resolved in seen_manifests:
            continue
        seen_manifests.add(resolved)
        merged.append(ManifestCandidate(manifest=relative_manifest, is_discovered=True))
    return tuple(merged)
