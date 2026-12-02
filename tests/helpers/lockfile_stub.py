"""Deterministic lockfile doubles for manifest-focused bump tests."""

import typing as typ
from pathlib import Path

from lading.commands import bump_lockfiles

if typ.TYPE_CHECKING:
    import pytest


def install_lockfile_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace lockfile discovery, planning, and regeneration with no-ops.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace the module-level helpers and the repository
        port methods that a bump would otherwise route to Cargo or Git.

    Notes
    -----
    Both the legacy module helpers and the repository port are replaced,
    because the pipeline consumes the port while older callers still use the
    helpers.
    """
    monkeypatch.setattr(
        bump_lockfiles,
        "merge_discovered_manifests",
        lambda _root, manifests, **_kwargs: tuple(manifests),
    )
    monkeypatch.setattr(
        bump_lockfiles,
        "regenerate_lockfiles",
        lambda *_args, **_kwargs: (),
    )
    from lading.commands.bump_lockfile_planning import LockfilePlan

    def empty_plan(
        _repository: object,
        workspace_root: Path,
        _manifests: object,
    ) -> LockfilePlan:
        """Return a plan with no lockfile work."""
        return LockfilePlan(root=workspace_root, manifests=(), lockfiles=())

    monkeypatch.setattr(
        bump_lockfiles.CargoLockfileRepository,
        "plan_lockfiles",
        empty_plan,
    )
    monkeypatch.setattr(
        bump_lockfiles.CargoLockfileRepository,
        "regenerate_planned",
        lambda _repository, _plan: (),
    )
