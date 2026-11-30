"""Scripted cases for the publish index-flag probe.

The real-Git cases live in
:mod:`tests.unit.publish.test_worktree_index_real_git_guard`.
"""

import collections.abc as cabc
import dataclasses as dc
from pathlib import Path

import pytest

from lading.commands import publish_worktree_index
from lading.commands.publish_errors import PublishPreflightError

from .worktree_guard_helpers import _dispatch_runner, _repo_responses

ResponseTable = dict[tuple[str, ...], tuple[int, str, str]]


def _changes(workspace_root: Path, responses: ResponseTable) -> tuple[str, ...]:
    """Return the hidden changes for a scripted repository probe."""
    git = publish_worktree_index._GuardGit(runner=_dispatch_runner(responses), env={})
    return publish_worktree_index._hidden_index_changes(workspace_root, git=git)


def _write_tracked(root: Path) -> None:
    """Create the modified regular file used by the content case."""
    (root / "tracked").write_text("modified\n", encoding="utf-8")


def _write_clean(root: Path) -> None:
    """Create the matching regular file used by the clean case."""
    (root / "tracked").write_text("same\n", encoding="utf-8")


def _write_executable(root: Path) -> None:
    """Create a non-executable file for the mode-change case."""
    script = root / "script"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o644)


def _link_new(root: Path) -> None:
    """Create a symlink whose target differs from the index blob."""
    (root / "link").symlink_to("new")


def _link_old(root: Path) -> None:
    """Create a symlink whose target matches the index blob."""
    (root / "link").symlink_to("old")


def _link_checked_out_as_file(root: Path) -> None:
    """Check the link entry out as the regular file ``core.symlinks=false`` makes."""
    (root / "link").write_text("target", encoding="utf-8")


def _write_nested(root: Path) -> None:
    """Create a tracked file inside a nested workspace directory."""
    workspace = root / "workspace"
    workspace.mkdir()
    (workspace / "inside.txt").write_text("modified\n", encoding="utf-8")


def _hash_response(root: Path, value: str) -> ResponseTable:
    """Return a hash-object response for the modified tracked file."""
    return {("git", "hash-object", "--", str(root / "tracked")): (0, value, "")}


def _hash_script(root: Path) -> ResponseTable:
    """Return a hash-object response for the executable-bit case."""
    return {("git", "hash-object", "--", str(root / "script")): (0, "deadbeef", "")}


def _hash_nested(root: Path) -> ResponseTable:
    """Return a hash-object response for the nested-workspace case."""
    path = root / "workspace" / "inside.txt"
    return {("git", "hash-object", "--", str(path)): (0, "cafebabe", "")}


def _cat_file_old(_root: Path) -> ResponseTable:
    """Return a cat-file response for the changed-symlink case."""
    return {("git", "cat-file", "-p", "deadbeef"): (0, "old", "")}


def _symlink_blob(root: Path, blob: str, *, symlinks: bool = True) -> ResponseTable:
    """Return the extra responses for a flagged symlink whose blob is ``blob``."""
    del root
    return {
        ("git", "cat-file", "-p", "deadbeef"): (0, blob, ""),
        (
            "git",
            "config",
            "--bool",
            "core.symlinks",
        ): (0, "true\n" if symlinks else "false\n", ""),
    }


def _symlink_responses(
    root: Path, *, blob: str, symlinks: bool = True
) -> ResponseTable:
    """Return index-probe responses for a flagged symlink entry."""
    return _repo_responses(
        root,
        flagged="h link\0",
        entries="120000 deadbeef 0\tlink\0",
        extra=_symlink_blob(root, blob, symlinks=symlinks),
    )


@dc.dataclass(frozen=True, slots=True)
class _IndexCase:
    """One scripted index-probe scenario and its expected result."""

    label: str
    flagged: str
    entries: str
    expected: tuple[str, ...] | None
    setup: cabc.Callable[[Path], None] | None = None
    responses: cabc.Callable[[Path], ResponseTable] | None = None
    workspace: str | None = None


_INDEX_CASES = (
    _IndexCase(
        label="content-change",
        flagged="h tracked\0S absent.toml\0",
        entries="100644 deadbeef 0\ttracked\0",
        expected=("tracked",),
        setup=_write_tracked,
        responses=lambda root: _hash_response(root, "cafebabe"),
    ),
    _IndexCase(
        label="clean-flagged-file",
        flagged="h tracked\0",
        entries="100644 deadbeef 0\ttracked\0",
        expected=(),
        setup=_write_clean,
        responses=lambda root: _hash_response(root, "deadbeef"),
    ),
    _IndexCase(
        label="sparse-entry",
        flagged="S absent.toml\0",
        entries="100644 deadbeef 0\tabsent.toml\0",
        expected=(),
    ),
    _IndexCase(
        label="both-flags-sparse",
        flagged="s absent.toml\0",
        entries="100644 deadbeef 0\tabsent.toml\0",
        expected=(),
    ),
    _IndexCase(
        label="assume-unchanged-deletion",
        flagged="h gone.txt\0",
        entries="100644 deadbeef 0\tgone.txt\0",
        expected=("gone.txt",),
    ),
    _IndexCase(
        label="executable-bit",
        flagged="h script\0",
        entries="100755 deadbeef 0\tscript\0",
        expected=("script",),
        setup=_write_executable,
        responses=_hash_script,
    ),
    _IndexCase(
        label="symlink-change",
        flagged="h link\0",
        entries="120000 deadbeef 0\tlink\0",
        expected=("link",),
        setup=_link_new,
        responses=_cat_file_old,
    ),
    _IndexCase(
        label="symlink-match",
        flagged="h link\0",
        entries="120000 deadbeef 0\tlink\0",
        expected=(),
        setup=_link_old,
        responses=_cat_file_old,
    ),
    _IndexCase(
        label="nested-workspace",
        flagged="h workspace/inside.txt\0",
        entries="100644 deadbeef 0\tworkspace/inside.txt\0",
        expected=("workspace/inside.txt",),
        setup=_write_nested,
        responses=_hash_nested,
        workspace="workspace",
    ),
    _IndexCase(
        label="non-utf8-flagged-name",
        flagged="h bad �\0",
        entries="",
        expected=None,
    ),
    _IndexCase(
        label="lossy-symlink-target",
        flagged="h link\0",
        entries="120000 deadbeef 0\tlink\0",
        expected=None,
        setup=_link_new,
        responses=lambda root: _symlink_blob(root, "tar\ufffdget"),
    ),
    _IndexCase(
        label="lossy-symlink-target-checked-out-as-file",
        flagged="h link\0",
        entries="120000 deadbeef 0\tlink\0",
        expected=None,
        setup=_link_checked_out_as_file,
        responses=lambda root: _symlink_blob(root, "tar\ufffdget", symlinks=False),
    ),
)


@pytest.mark.parametrize("case", _INDEX_CASES, ids=lambda case: case.label)
def test_hidden_index_probe_cases(case: _IndexCase, tmp_path: Path) -> None:
    """Each scripted flag scenario yields the expected hidden-path result."""
    if case.setup is not None:
        case.setup(tmp_path)
    workspace = tmp_path / case.workspace if case.workspace else tmp_path
    extra = case.responses(tmp_path) if case.responses is not None else None
    responses = _repo_responses(
        tmp_path,
        flagged=case.flagged,
        entries=case.entries,
        extra=extra,
    )
    if case.expected is None:
        with pytest.raises(PublishPreflightError, match="not valid UTF-8"):
            _changes(workspace, responses)
        return
    changes = _changes(workspace, responses)
    assert changes == case.expected, changes


def test_hidden_index_report_is_bounded() -> None:
    """At most twenty flagged paths are listed, plus the remainder count."""
    paths = tuple(f"file{index}.txt" for index in range(25))

    message = publish_worktree_index._hidden_index_message(paths)

    listed = [line for line in message.splitlines() if line.startswith("- ")]
    assert len(listed) == 21, "twenty entries plus the remainder line"
    assert listed[-1] == "- ... and 5 more", listed[-1]


def test_gitlink_directory_without_git_is_dirty(tmp_path: Path) -> None:
    """A non-empty gitlink directory without a Git directory fails closed."""
    module = tmp_path / "module"
    module.mkdir()
    (module / "file").write_text("content\n", encoding="utf-8")
    entry = publish_worktree_index._IndexEntry(mode="160000", object_hash="deadbeef")
    git = publish_worktree_index._GuardGit(runner=_dispatch_runner({}), env={})

    assert publish_worktree_index._gitlink_path_differs(module, entry, git=git), (
        "an unverifiable non-empty gitlink must not be treated as clean"
    )


def test_filemode_disabled_skips_executable_comparison(tmp_path: Path) -> None:
    """core.fileMode=false does not turn a mode mismatch into a change."""
    script = tmp_path / "script"
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(0o644)
    responses = _repo_responses(
        tmp_path,
        flagged="h script\0",
        entries="100755 deadbeef 0\tscript\0",
        extra={
            ("git", "config", "--bool", "core.fileMode"): (0, "false\n", ""),
            ("git", "hash-object", "--", str(script)): (0, "deadbeef", ""),
        },
    )

    changes = _changes(tmp_path, responses)
    assert not changes, changes


def test_symlink_checked_out_as_file_is_accepted(tmp_path: Path) -> None:
    """core.symlinks=false checks a link entry out as a regular file."""
    link = tmp_path / "link"
    link.write_text("old", encoding="utf-8")
    responses = _symlink_responses(tmp_path, blob="old", symlinks=False)

    changes = _changes(tmp_path, responses)
    assert not changes, changes


def test_symlink_dot_target_compared_without_normalisation(
    tmp_path: Path,
) -> None:
    """A symlink target of ./target stays distinct from target."""
    link = tmp_path / "link"
    link.symlink_to("./target")
    responses = _symlink_responses(tmp_path, blob="./target")

    changes = _changes(tmp_path, responses)
    assert not changes, changes


def test_symlink_checkout_crlf_change_is_reported(tmp_path: Path) -> None:
    """A CRLF-only change to a symlink checkout is not hidden by newline translation."""
    link = tmp_path / "link"
    link.write_bytes(b"old\r\n")
    responses = _symlink_responses(tmp_path, blob="old\n", symlinks=False)

    changes = _changes(tmp_path, responses)
    assert changes == ("link",), changes
