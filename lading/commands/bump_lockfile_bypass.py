"""Record tracked lockfiles that Cargo never regenerates.

A git-tracked ``Cargo.lock`` beside a workspace *member* is discovered by
:func:`lading.commands.bump_lockfile_manifests.merge_discovered_manifests`, but
``cargo metadata`` reports the outer workspace root for the member's manifest.
Regeneration therefore refreshes the outer lockfile and leaves the discovered
one untouched, which is exactly what Cargo does in a normal build.

That outcome is correct but silent: the discovered file keeps the old version
and the run reports success. This module makes the gap explicit so the bump
result can name it.

The classification is a by-product of the Cargo queries planning already
performs, so it costs no extra query and cannot disagree with the destinations
regeneration consumes.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

if typ.TYPE_CHECKING:
    from lading.utils.confinement import ConfinedPath

__all__ = ["BypassedLockfile", "ManifestLockfile", "classify_bypassed"]

_LOCKFILE_NAME = "Cargo.lock"


@dc.dataclass(frozen=True, slots=True)
class BypassedLockfile:
    """A tracked lockfile Cargo reads as part of another workspace.

    Attributes
    ----------
    lockfile : Path
        The tracked ``Cargo.lock`` beside the member manifest. Regeneration
        leaves it unchanged.
    workspace_lockfile : Path
        The lockfile Cargo reads for that manifest, and the one regeneration
        rewrites instead.
    """

    lockfile: Path
    workspace_lockfile: Path


@dc.dataclass(frozen=True, slots=True)
class ManifestLockfile:
    """The lockfile Cargo resolves for one candidate manifest.

    Attributes
    ----------
    manifest : ConfinedPath
        A validated candidate manifest inside the workspace.
    resolved : Path
        The lockfile Cargo reads for ``manifest``, which is also its
        regeneration destination.
    is_discovered : bool
        Whether git-tracked lockfile discovery contributed the manifest.
        A configured manifest is an explicit request, so it is never reported.
    """

    manifest: ConfinedPath
    resolved: Path
    is_discovered: bool


def classify_bypassed(
    observations: cabc.Sequence[ManifestLockfile],
) -> tuple[BypassedLockfile, ...]:
    """Return the discovered lockfiles Cargo resolves to another workspace.

    Parameters
    ----------
    observations : cabc.Sequence[ManifestLockfile]
        One entry per candidate manifest, in plan order.

    Returns
    -------
    tuple[BypassedLockfile, ...]
        Discovered lockfiles whose adjacent manifest belongs to a workspace
        rooted elsewhere, in plan order. A manifest whose resolved lockfile is
        the adjacent file is regenerated, so it never appears.

    Examples
    --------
    A member manifest resolves to the outer lockfile, so its adjacent file is
    bypassed. ``ConfinedPath`` is a value object, so the example runs without
    touching the filesystem:

    ```python
    from pathlib import Path

    from lading.commands.bump_lockfile_bypass import (
        ManifestLockfile,
        classify_bypassed,
    )
    from lading.utils.confinement import ConfinedPath

    classify_bypassed((
        ManifestLockfile(
            manifest=ConfinedPath(
                root=Path("/ws"), parts=("member", "Cargo.toml")
            ),
            resolved=Path("/ws/Cargo.lock"),
            is_discovered=True,
        ),
    ))
    # (BypassedLockfile(
    #     lockfile=Path("/ws/member/Cargo.lock"),
    #     workspace_lockfile=Path("/ws/Cargo.lock"),
    # ),)
    ```
    """
    return tuple(
        BypassedLockfile(
            lockfile=observation.manifest.path.parent / _LOCKFILE_NAME,
            workspace_lockfile=observation.resolved,
        )
        for observation in observations
        if observation.is_discovered
        and observation.resolved != observation.manifest.path.parent / _LOCKFILE_NAME
    )
