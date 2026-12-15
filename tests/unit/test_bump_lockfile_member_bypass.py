"""Unit tests for member lockfiles Cargo bypasses during planning.

A git-tracked ``Cargo.lock`` beside a workspace member is discovered, but Cargo
reports the outer workspace root for its manifest, so the member's own lockfile
is never regenerated. These tests pin the plan's record of that gap: the
planned destinations stay unchanged, and each bypassed file is named with the
workspace lockfile Cargo reads instead.
"""

from pathlib import Path

from lading.commands.bump_lockfile_planning import (
    CargoBindings,
    plan_lockfiles,
)
from tests.unit.lockfile_planning_helpers import (
    RecordingRunner,
    write_package,
    write_workspace,
)


def test_discovered_member_lockfile_is_reported_as_bypassed(tmp_path: Path) -> None:
    """A tracked member lockfile is recorded while the root stays the destination."""
    root = tmp_path.resolve()
    write_workspace(root, members=("crates/app",))
    member = write_package(root, "crates/app/Cargo.toml", standalone=False)
    (member.parent / "Cargo.lock").write_text("stale\n", encoding="utf-8")
    runner = RecordingRunner(
        metadata_root=root,
        roots_by_manifest={root / "Cargo.toml": root, member: root},
        tracked_lockfiles=(Path("crates/app/Cargo.lock"),),
    )

    plan = plan_lockfiles(root, (), cargo=CargoBindings(runner=runner, environ={}))

    assert plan.lockfiles == (root / "Cargo.lock",), (
        "a member manifest must not add a second regeneration destination"
    )
    assert [(entry.lockfile, entry.workspace_lockfile) for entry in plan.bypassed] == [
        (root / "crates/app/Cargo.lock", root / "Cargo.lock")
    ], "the bypassed member lockfile must name the workspace lockfile Cargo reads"


def test_configured_member_lockfile_is_not_reported_as_bypassed(
    tmp_path: Path,
) -> None:
    """A member manifest listed in configuration is not a discovered bypass."""
    root = tmp_path.resolve()
    write_workspace(root, members=("crates/app",))
    member = write_package(root, "crates/app/Cargo.toml", standalone=False)
    runner = RecordingRunner(
        metadata_root=root,
        roots_by_manifest={root / "Cargo.toml": root, member: root},
        tracked_lockfiles=(),
    )

    plan = plan_lockfiles(
        root,
        ("crates/app/Cargo.toml",),
        cargo=CargoBindings(runner=runner, environ={}),
    )

    assert not plan.bypassed, (
        "a configured manifest is an explicit request, not a silent drop"
    )


def test_a_standalone_nested_workspace_is_not_bypassed(tmp_path: Path) -> None:
    """A nested standalone lockfile is regenerated, so it is not bypassed."""
    root = tmp_path.resolve()
    write_workspace(root)
    nested = write_package(root, "fixtures/nested/Cargo.toml", standalone=True)
    (nested.parent / "Cargo.lock").write_text("fresh\n", encoding="utf-8")
    runner = RecordingRunner(
        metadata_root=root,
        roots_by_manifest={root / "Cargo.toml": root, nested: nested.parent},
        tracked_lockfiles=(Path("fixtures/nested/Cargo.lock"),),
    )

    plan = plan_lockfiles(root, (), cargo=CargoBindings(runner=runner, environ={}))

    assert plan.lockfiles == (root / "Cargo.lock", nested.parent / "Cargo.lock"), (
        "the nested workspace lockfile must remain a planned destination"
    )
    assert not plan.bypassed, (
        "a regenerated lockfile must never be reported as bypassed"
    )


def test_root_lockfile_is_not_bypassed(tmp_path: Path) -> None:
    """The workspace-root lockfile is planned, so it is never bypassed."""
    root = tmp_path.resolve()
    write_workspace(root)
    (root / "Cargo.lock").write_text("fresh\n", encoding="utf-8")
    runner = RecordingRunner(
        metadata_root=root,
        tracked_lockfiles=(Path("Cargo.lock"),),
    )

    plan = plan_lockfiles(root, (), cargo=CargoBindings(runner=runner, environ={}))

    assert plan.lockfiles == (root / "Cargo.lock",), (
        "the root lockfile must remain the only destination"
    )
    assert not plan.bypassed, "the root lockfile is regenerated, not bypassed"
