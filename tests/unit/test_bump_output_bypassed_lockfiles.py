"""Unit tests for reporting lockfiles a bump run leaves stale (issue #451).

A git-tracked ``Cargo.lock`` beside a workspace member is discovered but Cargo
never regenerates it. These tests pin how the result message names that file:
the body gains one explanatory line, while the header counts and every
other category remain unchanged. A member of a nested workspace must name that
workspace's lockfile rather than the root one Cargo never reads for it.
"""

from pathlib import Path

from lading.commands import bump_output
from lading.commands.bump_lockfile_bypass import BypassedLockfile


def _bypassed(root: Path, lockfile: str, workspace_lockfile: str) -> BypassedLockfile:
    """Return a bypassed record rooted at ``root``."""
    return BypassedLockfile(
        lockfile=root / lockfile,
        workspace_lockfile=root / workspace_lockfile,
    )


def test_bypassed_lockfile_is_reported_in_live_and_dry_runs(tmp_path: Path) -> None:
    """A bypassed lockfile follows the regenerated lockfiles in both modes."""
    root = tmp_path
    changes = bump_output.BumpChanges(
        manifests=(root / "Cargo.toml", root / "test_support" / "Cargo.toml"),
        lockfiles=(root / "Cargo.lock",),
        bypassed=(_bypassed(root, "test_support/Cargo.lock", "Cargo.lock"),),
    )

    live = bump_output._format_result_message(
        changes, "0.1.0", dry_run=False, workspace_root=root
    )
    dry_run = bump_output._format_result_message(
        changes, "0.1.0", dry_run=True, workspace_root=root
    )

    expected_body = [
        "- Cargo.toml",
        "- test_support/Cargo.toml",
        "- Cargo.lock (lockfile)",
        (
            "- test_support/Cargo.lock (lockfile, not regenerated: member of the "
            "root workspace; Cargo reads Cargo.lock)"
        ),
    ]
    assert live.splitlines() == [
        "Updated version to 0.1.0 in 2 manifest(s) and 1 lockfile(s):",
        *expected_body,
    ], "the live run must name the bypassed lockfile after the regenerated ones"
    assert dry_run.splitlines() == [
        "Dry run; would update version to 0.1.0 in 2 manifest(s) and 1 lockfile(s):",
        *expected_body,
    ], "a dry run must name the bypassed lockfile too"


def test_bypassed_lockfiles_are_sorted_by_path(tmp_path: Path) -> None:
    """Bypassed entries follow a stable path order regardless of discovery."""
    root = tmp_path
    changes = bump_output.BumpChanges(
        manifests=(root / "Cargo.toml",),
        lockfiles=(root / "Cargo.lock",),
        bypassed=(
            _bypassed(root, "z/Cargo.lock", "Cargo.lock"),
            _bypassed(root, "a/Cargo.lock", "Cargo.lock"),
        ),
    )

    message = bump_output._format_result_message(
        changes, "1.0.0", dry_run=False, workspace_root=root
    )

    assert message.splitlines()[2:] == [
        "- Cargo.lock (lockfile)",
        (
            "- a/Cargo.lock (lockfile, not regenerated: member of the root "
            "workspace; Cargo reads Cargo.lock)"
        ),
        (
            "- z/Cargo.lock (lockfile, not regenerated: member of the root "
            "workspace; Cargo reads Cargo.lock)"
        ),
    ], "bypassed entries must be sorted by path"


def test_nested_workspace_member_names_its_own_lockfile(tmp_path: Path) -> None:
    """A member of a nested workspace names that workspace's lockfile."""
    root = tmp_path
    changes = bump_output.BumpChanges(
        manifests=(root / "Cargo.toml",),
        lockfiles=(root / "Cargo.lock",),
        bypassed=(
            _bypassed(
                root, "fixtures/nested/member/Cargo.lock", "fixtures/nested/Cargo.lock"
            ),
        ),
    )

    message = bump_output._format_result_message(
        changes, "1.0.0", dry_run=False, workspace_root=root
    )

    assert (
        "- fixtures/nested/member/Cargo.lock (lockfile, not regenerated: member "
        "of the fixtures/nested workspace; Cargo reads fixtures/nested/Cargo.lock)"
    ) in message.splitlines(), (
        "a nested-workspace member must name its own workspace lockfile, not "
        f"the root one; got:\n{message}"
    )


def test_bypassed_only_changes_do_not_create_a_summary(tmp_path: Path) -> None:
    """A bypassed entry without any changed category still renders the no-op."""
    changes = bump_output.BumpChanges(
        bypassed=(_bypassed(tmp_path, "member/Cargo.lock", "Cargo.lock"),)
    )

    message = bump_output._format_result_message(
        changes, "1.0.0", dry_run=False, workspace_root=tmp_path
    )

    assert message == "No manifest changes required; all versions already 1.0.0.", (
        "a bypassed entry only annotates a run that changed something"
    )
