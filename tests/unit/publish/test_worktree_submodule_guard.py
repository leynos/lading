"""Real-Git submodule tests for the publish working-tree guard."""

import os
import shutil
from pathlib import Path

import pytest

from lading.commands import publish_worktree
from lading.commands.publish_errors import PublishPreflightError
from lading.runtime import subprocess_runner

from .worktree_guard_helpers import _init_repo, _run_git


def _source_repo(root: Path) -> Path:
    """Create a committed repository to use as a submodule source."""
    source = root / "source"
    source.mkdir()
    _init_repo(source)
    (source / "file").write_text("original\n", encoding="utf-8")
    _run_git(source, "add", "-A")
    _run_git(source, "commit", "-qm", "initial")
    return source


def _main_with_submodule(root: Path) -> tuple[Path, Path]:
    """Create a parent repository with one initialized submodule."""
    source = _source_repo(root)
    main = root / "main"
    main.mkdir()
    _init_repo(main)
    _run_git(
        main,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(source),
        "module",
    )
    _run_git(main, "commit", "-qm", "add submodule")
    return main, main / "module"


def test_clean_flagged_submodule_is_accepted(tmp_path: Path) -> None:
    """A clean submodule with a flagged gitlink is not reported dirty."""
    main, _module = _main_with_submodule(tmp_path)
    _run_git(main, "update-index", "--assume-unchanged", "module")

    publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_flagged_change_inside_submodule_is_rejected(tmp_path: Path) -> None:
    """A hidden change inside an initialized submodule fails the guard."""
    main, module = _main_with_submodule(tmp_path)
    _run_git(module, "update-index", "--assume-unchanged", "file")
    (module / "file").write_text("modified\n", encoding="utf-8")

    with pytest.raises(PublishPreflightError, match="Submodule"):
        publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_non_utf8_submodule_name_fails_closed(tmp_path: Path) -> None:
    """A submodule whose name is not valid UTF-8 fails closed."""
    source = _source_repo(tmp_path)
    main = tmp_path / "main"
    main.mkdir()
    _init_repo(main)
    name = os.fsdecode(b"module \xff")
    _run_git(
        main,
        "-c",
        "protocol.file.allow=always",
        "submodule",
        "add",
        "-q",
        str(source),
        name,
    )
    _run_git(main, "commit", "-qm", "add submodule")

    with pytest.raises(PublishPreflightError, match="submodule path"):
        publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_content_gitlink_without_git_fails_closed(tmp_path: Path) -> None:
    """A content-bearing gitlink without a Git directory fails closed."""
    main, module = _main_with_submodule(tmp_path)
    (module / ".git").unlink()
    (module / "file").write_text("modified\n", encoding="utf-8")

    with pytest.raises(PublishPreflightError, match="no Git directory"):
        publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_gitlink_replaced_by_file_fails_closed(tmp_path: Path) -> None:
    """A flagged gitlink replaced by a regular file fails closed."""
    main, module = _main_with_submodule(tmp_path)
    _run_git(main, "update-index", "--skip-worktree", "module")
    shutil.rmtree(module)
    module.write_text("replacement\n", encoding="utf-8")

    with pytest.raises(PublishPreflightError, match="hidden by Git index flags"):
        publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_assume_unchanged_gitlink_deletion_fails_closed(
    tmp_path: Path,
) -> None:
    """A deleted assume-unchanged gitlink is reported as a deletion."""
    main, module = _main_with_submodule(tmp_path)
    _run_git(main, "update-index", "--assume-unchanged", "module")
    shutil.rmtree(module)

    with pytest.raises(PublishPreflightError, match="hidden by Git index flags"):
        publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)


def test_skip_worktree_gitlink_deletion_is_sparse(tmp_path: Path) -> None:
    """A deleted skip-worktree gitlink is a sparse-checkout entry."""
    main, module = _main_with_submodule(tmp_path)
    _run_git(main, "update-index", "--skip-worktree", "module")
    shutil.rmtree(module)

    publish_worktree._verify_clean_working_tree(main, runner=subprocess_runner)
