"""Unit tests for the pipeline's Cargo configuration write-overlap gate."""

from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import bump_cargo_trust, bump_pipeline
from lading.commands.bump import BumpOptions
from lading.commands.bump_cargo_trust import CargoTrustSnapshot
from lading.commands.bump_lockfile_planning import LockfilePlan
from lading.commands.bump_manifests import _BumpContext
from lading.commands.bump_plan import BumpPlan, PlannedWrite, WriteCategory
from lading.utils.confinement import (
    BumpPreflightError,
    ConfinedPath,
    confine_relative_path,
)
from lading.workspace import WorkspaceGraph


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    from lading.utils.confinement import ConfineOptions

    return confine_relative_path(
        root, relative, key="test", options=ConfineOptions(may_create=True)
    )


def _context(root: Path, trust: CargoTrustSnapshot | None) -> _BumpContext:
    """Return a bump context carrying ``trust`` (or ``None``)."""
    configuration = config_module.LadingConfig()
    workspace = WorkspaceGraph(workspace_root=root, crates=())
    return _BumpContext(
        root_path=root,
        configuration=configuration,
        workspace=workspace,
        base_options=BumpOptions(configuration=configuration, workspace=workspace),
        workspace_manifest=root / "Cargo.toml",
        excluded=frozenset(),
        updated_crate_names=frozenset(),
        trust=trust,
    )


def _plan_with_proposal(root: Path, relative: str) -> BumpPlan:
    """Return a plan holding one proposal at ``relative``."""
    proposal = PlannedWrite(
        path=_confined(root, relative),
        content="x",
        categories=frozenset({WriteCategory.MANIFEST}),
    )
    return BumpPlan(target_version="1.2.3", proposals=(proposal,))


def _approved_trust(root: Path) -> CargoTrustSnapshot:
    """Return a trust snapshot approving the workspace Cargo configuration.

    The trust decision probes every real ancestor of ``root``; skip when the
    host ancestry already carries Cargo configuration it does not control.

    Returns
    -------
    CargoTrustSnapshot
        The decision approving the workspace configuration.
    """
    for ancestor in root.parents:
        cargo_dir = ancestor / ".cargo"
        if (cargo_dir / "config").is_file() or (cargo_dir / "config.toml").is_file():
            pytest.skip("host ancestry carries Cargo configuration")
    (root / ".cargo").mkdir(parents=True, exist_ok=True)
    (root / ".cargo" / "config.toml").write_text("[alias]\na = 1\n", encoding="utf-8")
    return bump_cargo_trust.establish_cargo_trust(
        root, {}, trust_workspace=True, system_probe=lambda _root: ()
    )


def test_gate_is_a_noop_without_trust(tmp_path: Path) -> None:
    """With no trust decision, the gate does nothing."""
    root = tmp_path.resolve()
    plan = _plan_with_proposal(root, "Cargo.toml")
    bump_pipeline._reject_config_targets(_context(root, None), plan)


def test_gate_rejects_a_proposal_targeting_an_approved_file(tmp_path: Path) -> None:
    """A proposal that would overwrite an approved config file is refused."""
    root = tmp_path.resolve()
    trust = _approved_trust(root)
    plan = _plan_with_proposal(root, ".cargo/config.toml")

    with pytest.raises(BumpPreflightError):
        bump_pipeline._reject_config_targets(_context(root, trust), plan)


def test_gate_rejects_a_lockfile_destination_overlapping_approved(
    tmp_path: Path,
) -> None:
    """A planned lockfile that lands on an approved file is refused."""
    root = tmp_path.resolve()
    trust = _approved_trust(root)
    lockfiles = LockfilePlan(
        root=root,
        manifests=(root / "Cargo.toml",),
        lockfiles=(root / ".cargo" / "config.toml",),
    )
    plan = BumpPlan(target_version="1.2.3", proposals=(), lockfiles=lockfiles)

    with pytest.raises(BumpPreflightError):
        bump_pipeline._reject_config_targets(_context(root, trust), plan)
