"""Refuse a bump write plan that would modify a Cargo configuration input.

The trust decision governs the Cargo configuration a bump may load. A bump
rewrites manifests and documentation, never configuration, so a planned target
that lands on an approved file, or on a recorded absent optional include, would
change what Cargo loads. Keeping this write-target check beside the write-plan
boundary lets launch policy and write-target validation change independently.

Examples
--------
>>> from pathlib import Path
>>> from lading.commands.bump_cargo_trust import CargoTrustSnapshot
>>> snapshot = CargoTrustSnapshot(
...     workspace_root=Path("/ws"),
...     consent=False,
...     sources=(),
...     digests={},
...     absent_optionals=(),
... )
>>> protected_config_paths(snapshot)
frozenset()
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path

if typ.TYPE_CHECKING:  # pragma: no cover - typing aid only
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot

from lading.utils.confinement import BumpPreflightError

__all__ = ["protected_config_paths", "reject_config_write_overlap"]


def protected_config_paths(snapshot: CargoTrustSnapshot) -> frozenset[Path]:
    """Return the canonical paths the trust decision governs.

    Parameters
    ----------
    snapshot : CargoTrustSnapshot
        The trust decision in force for this run.

    Returns
    -------
    frozenset[Path]
        The approved files and recorded absent optional includes, resolved.
    """
    protected = {source.path.resolve() for source in snapshot.sources}
    protected.update(option.resolve() for option in snapshot.absent_optionals)
    return frozenset(protected)


def reject_config_write_overlap(
    snapshot: CargoTrustSnapshot,
    targets: cabc.Iterable[Path],
) -> None:
    """Refuse a write plan that would modify a configuration input.

    Parameters
    ----------
    snapshot : CargoTrustSnapshot
        The trust decision in force for this run.
    targets : cabc.Iterable[Path]
        Every path the plan intends to write.

    Raises
    ------
    BumpPreflightError
        If a target is an approved file or a recorded absent optional include.
    """
    protected = protected_config_paths(snapshot)
    for target in targets:
        if target.resolve() in protected:
            message = (
                f"the bump write plan targets the Cargo configuration "
                f"{target}, which the trust decision governs; refusing to "
                "change configuration the run was approved to load"
            )
            raise BumpPreflightError(message)
