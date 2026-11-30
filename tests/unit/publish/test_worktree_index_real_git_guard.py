"""Real-Git cases for the publish index-flag probe.

The scripted cases live in :mod:`tests.unit.publish.test_worktree_index_guard`.
These run actual ``git`` commands, because the behaviours they pin — root
handling, index flags, file modes, and symlink configuration — only exist once
Git has produced them.
"""

import os
from pathlib import Path

import pytest

from lading.commands import publish_worktree_index
from lading.commands.publish_errors import PublishPreflightError
from lading.runtime import subprocess_runner

from .worktree_guard_helpers import _init_repo, _run_git


def _changes(workspace_root: Path) -> tuple[str, ...]:
    """Return the hidden changes for a real repository."""
    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )
    return publish_worktree_index._hidden_index_changes(workspace_root, git=git)


def _prepare_flagged_repo(repo: Path, relative_path: str, *, flag: str) -> Path:
    """Commit ``relative_path``, flag it, then modify its content."""
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "user.email", "test@example.invalid")
    tracked = repo / relative_path
    tracked.write_bytes(b"committed\n")
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-qm", "initial")
    _run_git(repo, "update-index", f"--{flag}", relative_path)
    tracked.write_bytes(b"modified\n")
    return tracked


def _flagged_root_with_sibling(
    tmp_path: Path, workspace_name: str, sibling_name: str
) -> Path:
    """Create a flagged repository and a similarly named sibling."""
    workspace = tmp_path / workspace_name
    workspace.mkdir()
    _prepare_flagged_repo(workspace, "tracked", flag="assume-unchanged")
    sibling = tmp_path / sibling_name
    sibling.mkdir()
    _init_repo(sibling)
    return workspace


def test_real_git_nested_workspace_flagged_change(tmp_path: Path) -> None:
    """A change flagged inside a nested workspace keeps its repository path."""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _prepare_flagged_repo(tmp_path, "workspace/inside.txt", flag="skip-worktree")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(workspace, git=git)
    assert changes == ("workspace/inside.txt",), changes


def test_real_git_both_flags_absent_path_is_sparse(tmp_path: Path) -> None:
    """A path with both index flags and no file is a sparse entry."""
    _run_git(tmp_path, "init", "-q")
    _run_git(tmp_path, "config", "user.name", "Test")
    _run_git(tmp_path, "config", "user.email", "test@example.invalid")
    tracked = tmp_path / "tracked"
    tracked.write_text("committed\n", encoding="utf-8")
    _run_git(tmp_path, "add", "-A")
    _run_git(tmp_path, "commit", "-qm", "initial")
    _run_git(tmp_path, "update-index", "--skip-worktree", "tracked")
    _run_git(tmp_path, "update-index", "--assume-unchanged", "tracked")
    tracked.unlink()

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(tmp_path, git=git)
    assert not changes, (
        "combined skip-worktree and assume-unchanged is still a sparse entry"
    )


def test_real_git_invalid_utf8_flagged_name_fails_closed(
    tmp_path: Path,
) -> None:
    """A flagged path with invalid bytes cannot be verified safely."""
    name = os.fsdecode(b"bad \xff.txt")
    _prepare_flagged_repo(tmp_path, name, flag="assume-unchanged")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    with pytest.raises(PublishPreflightError, match="not valid UTF-8"):
        publish_worktree_index._hidden_index_changes(tmp_path, git=git)


def test_real_git_literal_replacement_name_fails_closed(
    tmp_path: Path,
) -> None:
    """A literal U+FFFD is indistinguishable and also fails closed."""
    _prepare_flagged_repo(tmp_path, "valid �.txt", flag="assume-unchanged")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    with pytest.raises(PublishPreflightError, match="not valid UTF-8"):
        publish_worktree_index._hidden_index_changes(tmp_path, git=git)


def test_real_git_trailing_space_root_is_preserved(tmp_path: Path) -> None:
    """A repository root ending in a space is not confused with a sibling."""
    workspace = _flagged_root_with_sibling(tmp_path, "repo ", "repo")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(workspace, git=git)
    assert changes == ("tracked",), changes


def test_real_git_group_executable_change_is_reported(tmp_path: Path) -> None:
    """Git's owner-executable bit is compared, not any execute bit."""
    _init_repo(tmp_path)
    script = tmp_path / "script"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o755)
    _run_git(tmp_path, "add", "-A")
    _run_git(tmp_path, "commit", "-qm", "initial")
    _run_git(tmp_path, "update-index", "--assume-unchanged", "script")
    script.chmod(0o654)

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(tmp_path, git=git)
    assert changes == ("script",), changes


def test_real_git_newline_root_is_preserved(tmp_path: Path) -> None:
    """A repository root ending in a newline is not confused with a sibling."""
    workspace = _flagged_root_with_sibling(tmp_path, "repo\n", "repo")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(workspace, git=git)
    assert changes == ("tracked",), changes


def test_real_git_carriage_return_root_is_preserved(tmp_path: Path) -> None:
    """A root ending in a carriage return keeps that path character."""
    workspace = _flagged_root_with_sibling(tmp_path, "repo\r", "repo")

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    changes = publish_worktree_index._hidden_index_changes(workspace, git=git)
    assert changes == ("tracked",), changes


def test_real_git_non_utf8_root_fails_closed(tmp_path: Path) -> None:
    """An ambiguous non-UTF-8 repository root fails closed."""
    workspace = _flagged_root_with_sibling(
        tmp_path, os.fsdecode(b"repo \xff"), "repo \ufffd"
    )

    git = publish_worktree_index._GuardGit(
        runner=subprocess_runner,
        env=publish_worktree_index._scrubbed_environment(None),
    )

    with pytest.raises(PublishPreflightError, match="not valid UTF-8"):
        publish_worktree_index._hidden_index_changes(workspace, git=git)
