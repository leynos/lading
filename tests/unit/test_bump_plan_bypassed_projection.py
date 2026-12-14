"""Unit tests for the plan-to-report projection of bypassed lockfiles."""

from pathlib import Path

from lading.commands.bump_lockfile_bypass import BypassedLockfile
from lading.commands.bump_plan import WriteCategory, changes_from_plan
from lading.commands.bump_plan_builder import PlanBuilder
from lading.utils.confinement import ConfinedPath, ConfineOptions, confine_relative_path


def test_changes_from_plan_projects_bypassed_lockfiles(tmp_path: Path) -> None:
    """Bypassed lockfiles reach the report without becoming a change category."""
    root = tmp_path.resolve()
    builder = PlanBuilder(root=root)
    plan = builder.build(target_version="1.0.0", lockfiles=None)
    bypassed = BypassedLockfile(
        lockfile=root / "test_support" / "Cargo.lock",
        workspace_lockfile=root / "Cargo.lock",
    )

    changes = changes_from_plan(plan, bypassed=(bypassed,))

    assert changes.bypassed == (bypassed,), (
        "the report must carry every bypassed lockfile record"
    )
    assert changes.lockfiles == (), (
        "a bypassed lockfile must not count as a regenerated lockfile"
    )


def test_changes_from_plan_keeps_bypassed_separate_from_lockfiles(
    tmp_path: Path,
) -> None:
    """Regenerated and bypassed lockfiles stay in distinct report fields."""
    root = tmp_path.resolve()
    builder = PlanBuilder(root=root)
    builder.propose(
        _confined(root, "Cargo.toml"), 'version = "1.0.0"\n', WriteCategory.MANIFEST
    )
    plan = builder.build(target_version="1.0.0", lockfiles=None)

    bypassed = BypassedLockfile(
        lockfile=root / "member" / "Cargo.lock",
        workspace_lockfile=root / "Cargo.lock",
    )

    changes = changes_from_plan(
        plan,
        lockfiles=(root / "Cargo.lock",),
        bypassed=(bypassed,),
    )

    assert changes.lockfiles == (root / "Cargo.lock",), (
        "regenerated lockfiles keep their own field"
    )
    assert changes.bypassed == (bypassed,), "bypassed lockfiles keep their own field"


def test_bypassed_lockfile_defaults_to_empty(tmp_path: Path) -> None:
    """A plan without bypassed lockfiles reports none."""
    root = tmp_path.resolve()
    builder = PlanBuilder(root=root)
    plan = builder.build(target_version="1.0.0", lockfiles=None)

    changes = changes_from_plan(plan)

    assert not changes.bypassed, "the projection defaults to no bypassed files"


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    return confine_relative_path(
        root, relative, key="test", options=ConfineOptions(may_create=True)
    )
