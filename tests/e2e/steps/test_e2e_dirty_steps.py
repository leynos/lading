"""End-to-end dirty-tree step definitions.

These steps dirty the E2E Git repository with renames, spaced paths, index
flags, and non-UTF-8 names. They share the workspace fixtures in
:mod:`tests.e2e.steps.test_e2e_steps`.
"""

import os
import typing as typ
from pathlib import Path

from pytest_bdd import when

from tests.e2e.helpers import git_helpers


@when("I stage a rename and an untracked file with spaces in the E2E workspace")
def when_stage_rename_and_untracked_file(e2e_state: dict[str, typ.Any]) -> None:
    """Dirty the repository with a staged rename and an untracked spaced path."""
    repo_root: Path = e2e_state["git_repo"]
    git_helpers.git_mv(repo_root, "README.md", "README live.md")
    (repo_root / "notes and plans.txt").write_text("draft notes\n", encoding="utf-8")


@when("I create a non-UTF-8 tracked rename in the E2E workspace")
def when_create_non_utf8_rename(e2e_state: dict[str, typ.Any]) -> None:
    """Commit a file with a non-UTF-8 name, then rename it to another."""
    repo_root: Path = e2e_state["git_repo"]
    old_path = repo_root / os.fsdecode(b"old \xff.txt")
    old_path.write_bytes(b"tracked\n")
    git_helpers.git_add_all(repo_root)
    git_helpers.git_commit(repo_root, "Add non-UTF-8 path")
    old_path.rename(repo_root / os.fsdecode(b"new \xfe.txt"))
    git_helpers.git_add_all(repo_root)


@when(
    "I hide a modified non-UTF-8 tracked file behind an index flag in the E2E workspace"
)
def when_hide_non_utf8_flagged_file(e2e_state: dict[str, typ.Any]) -> None:
    """Commit a non-UTF-8 file, flag it assume-unchanged, then modify it."""
    repo_root: Path = e2e_state["git_repo"]
    name = os.fsdecode(b"flagged \xff.txt")
    path = repo_root / name
    path.write_bytes(b"tracked\n")
    git_helpers.git_add_all(repo_root)
    git_helpers.git_commit(repo_root, "Add flagged non-UTF-8 path")
    git_helpers.git_update_index_flag(repo_root, "assume-unchanged", name)
    path.write_bytes(b"modified\n")


@when("I mark a modified tracked file assume-unchanged in the E2E workspace")
def when_mark_modified_file_assume_unchanged(
    e2e_state: dict[str, typ.Any],
) -> None:
    """Modify a tracked file and hide the change behind an index flag."""
    repo_root: Path = e2e_state["git_repo"]
    readme = repo_root / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "\nlocal note\n", encoding="utf-8"
    )
    git_helpers.git_update_index_flag(repo_root, "assume-unchanged", "README.md")
