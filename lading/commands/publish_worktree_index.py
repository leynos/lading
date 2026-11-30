"""Index-flag probes for the publish working-tree guard.

Git status hides changes to tracked files marked ``assume-unchanged`` or
``skip-worktree``. This module reads the index flags and compares each flagged
path with its stage-zero entry in content, executable bit, type, and existence.
It runs from the repository root so flags anywhere in the repository are
considered, even when the workspace is a nested directory.

A path whose decoded name contains the UTF-8 replacement character cannot be
identified safely through the string-based command runner, so the probe fails
closed rather than guessing at the bytes.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import stat
import typing as typ
from pathlib import Path

from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_worktree_report import _bounded_report
from lading.runtime import CaptureControls
from lading.utils.process import append_detail, command_detail

if typ.TYPE_CHECKING:
    from lading.runtime import CommandRunner

LOGGER = logging.getLogger(__name__)

# These variables redirect Git at an unrelated repository or index. An
# inherited value would let the guard inspect something other than the
# workspace it was asked to protect.
_GIT_REPOSITORY_SELECTORS = frozenset({
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_COMMON_DIR",
})

_HIDDEN_INDEX_ADVICE = (
    "Workspace has uncommitted changes hidden by Git index flags "
    "(assume-unchanged or skip-worktree); clear the flags and commit or stash "
    "the changes before publishing, or use --no-forbid-dirty "
    "(PublishOptions(allow_dirty=True)) when the dirty state is deliberate."
)
_HIDDEN_INDEX_HEADER = "Paths hidden by Git index flags:"
_NORMAL_INDEX_TAG = "H"
_INDEX_TAG_OFFSET = 2
_INDEX_METADATA_FIELDS = 3
_INDEX_STAGE_ZERO = "0"
_INDEX_MODE_SYMLINK = "120000"
_INDEX_MODE_EXECUTABLE = "100755"
_INDEX_MODE_GITLINK = "160000"
_SPARSE_INDEX_TAG = "S"
_REPLACEMENT_CHARACTER = "\ufffd"


@dc.dataclass(frozen=True, slots=True)
class _GuardGit:
    """The runner and scrubbed environment used by guard probes."""

    runner: CommandRunner
    env: cabc.Mapping[str, str]

    def run(self, command: tuple[str, ...], cwd: Path) -> tuple[int, str, str]:
        """Run one command quietly in ``cwd``."""
        return self.runner(
            command,
            cwd=cwd,
            env=self.env,
            controls=CaptureControls(echo_stdout=False),
        )


def _scrubbed_environment(
    env: cabc.Mapping[str, str] | None,
) -> dict[str, str]:
    """Return ``env`` without Git repository selectors.

    Returns
    -------
    dict[str, str]
        A copy of the caller's environment, or of the process environment
        when ``env`` is :data:`None`, minus the selectors that would point Git
        at another repository or index.
    """
    source = os.environ if env is None else env
    return {
        key: value
        for key, value in source.items()
        if key not in _GIT_REPOSITORY_SELECTORS
    }


@dc.dataclass(frozen=True, slots=True)
class _FlaggedPath:
    """A tracked path and the ``ls-files -v`` tag that flags it."""

    tag: str
    path: str


@dc.dataclass(frozen=True, slots=True)
class _IndexEntry:
    """The stage-zero mode and blob hash for a tracked path."""

    mode: str
    object_hash: str


def _flagged_index_paths(stdout: str) -> tuple[_FlaggedPath, ...]:
    """Return paths whose ``ls-files -v`` tag is not the normal cached tag."""
    flagged: list[_FlaggedPath] = []
    for record in stdout.split("\0"):
        if len(record) <= _INDEX_TAG_OFFSET:
            continue
        if record[1] != " " or record[0] == _NORMAL_INDEX_TAG:
            continue
        flagged.append(_FlaggedPath(tag=record[0], path=record[_INDEX_TAG_OFFSET:]))
    return tuple(flagged)


def _index_entries(stdout: str) -> dict[str, _IndexEntry]:
    """Return stage-zero index entries keyed by path."""
    entries: dict[str, _IndexEntry] = {}
    for record in stdout.split("\0"):
        metadata, separator, path = record.partition("\t")
        if not separator:
            continue
        fields = metadata.split()
        if len(fields) >= _INDEX_METADATA_FIELDS and fields[2] == _INDEX_STAGE_ZERO:
            entries[path] = _IndexEntry(mode=fields[0], object_hash=fields[1])
    return entries


def _repository_root(workspace_root: Path, *, git: _GuardGit) -> Path:
    """Return the repository root Git reports for ``workspace_root``."""
    exit_code, stdout, stderr = git.run(
        ("git", "rev-parse", "--show-toplevel"), workspace_root
    )
    if exit_code != 0:
        _raise_git_failure("git rev-parse --show-toplevel", stdout, stderr)
    # Remove exactly the platform's line terminator: a repository root may
    # legitimately end with spaces, carriage returns, or newline characters.
    if os.name == "nt" and stdout.endswith("\r\n"):
        stdout = stdout[:-2]
    elif stdout.endswith("\n"):
        stdout = stdout[:-1]
    if _REPLACEMENT_CHARACTER in stdout:
        _raise_unverifiable(1, "repository root", "Rename the workspace directory")
    return Path(stdout)


def _path_exists(path: Path) -> bool:
    """Return whether ``path`` exists, including a broken symlink."""
    return path.is_symlink() or path.exists()


def _is_executable(path: Path) -> bool:
    """Return whether Git would record ``path`` as executable."""
    return bool(path.stat().st_mode & stat.S_IXUSR)


def _git_config_bool(git: _GuardGit, cwd: Path, key: str, *, default: bool) -> bool:
    """Return a boolean Git configuration value, or ``default`` when unset."""
    exit_code, stdout, _stderr = git.run(("git", "config", "--bool", key), cwd)
    if exit_code != 0:
        return default
    value = stdout.strip()
    return default if not value else value == "true"


def _core_file_mode(*, git: _GuardGit, cwd: Path) -> bool:
    """Return whether Git honours checkout executable bits."""
    return _git_config_bool(git, cwd, "core.fileMode", default=True)


def _core_symlinks(*, git: _GuardGit, cwd: Path) -> bool:
    """Return whether Git checks symlinks out as symlinks."""
    return _git_config_bool(git, cwd, "core.symlinks", default=True)


def _read_link_target(candidate: Path) -> str:
    """Return a symlink target without pathlib normalisation."""
    return os.readlink(candidate)  # ruff: ignore[os-readlink] - pathlib normalises ./target


def _raise_unverifiable_target() -> typ.Never:
    """Raise for a symlink target the runner decoded lossily."""
    _raise_unverifiable(1, "index-flagged symlink target(s)", "Rename the target")


def _symlink_differs(candidate: Path, entry: _IndexEntry, *, git: _GuardGit) -> bool:
    """Return whether a flagged symlink's target differs from its index blob."""
    exit_code, stdout, _stderr = git.run(
        ("git", "cat-file", "-p", entry.object_hash), candidate.parent
    )
    if exit_code != 0:
        return True
    if _REPLACEMENT_CHARACTER in stdout:
        # The runner decodes with replacement, so a target that is not valid
        # UTF-8 arrives as U+FFFD and could compare equal to a working-tree
        # target that holds that character literally. Fail closed instead.
        _raise_unverifiable_target()
    if candidate.is_symlink():
        return _read_link_target(candidate) != stdout
    if candidate.is_file() and not _core_symlinks(git=git, cwd=candidate.parent):
        # core.symlinks=false checks a symlink entry out as a regular file
        # whose content is the link target.
        return (
            candidate.read_bytes().decode("utf-8", errors="surrogateescape") != stdout
        )
    return True


def _regular_file_differs(
    candidate: Path, entry: _IndexEntry, *, git: _GuardGit
) -> bool:
    """Return whether a flagged regular file differs in mode or content."""
    if _core_file_mode(git=git, cwd=candidate.parent) and _is_executable(candidate) != (
        entry.mode == _INDEX_MODE_EXECUTABLE
    ):
        return True
    exit_code, stdout, _stderr = git.run(
        ("git", "hash-object", "--", str(candidate)), candidate.parent
    )
    return exit_code != 0 or stdout.strip() != entry.object_hash


def _gitlink_differs(candidate: Path, entry: _IndexEntry, *, git: _GuardGit) -> bool:
    """Return whether an initialized submodule's HEAD differs from its gitlink."""
    exit_code, stdout, _stderr = git.run(("git", "rev-parse", "HEAD"), candidate)
    return exit_code != 0 or stdout.strip() != entry.object_hash


def _gitlink_path_differs(
    candidate: Path, entry: _IndexEntry, *, git: _GuardGit
) -> bool:
    """Return whether a submodule checkout differs from its gitlink."""
    if candidate.is_symlink() or not candidate.is_dir():
        # An existing non-directory at a gitlink path is a type change.
        return _path_exists(candidate)
    if (candidate / ".git").exists():
        return _gitlink_differs(candidate, entry, git=git)
    # A non-empty directory without a Git directory cannot be verified;
    # fail closed rather than assuming it is an uninitialised checkout.
    return any(candidate.iterdir())


def _flagged_path_differs(
    repo_root: Path,
    flagged: _FlaggedPath,
    entry: _IndexEntry | None,
    *,
    git: _GuardGit,
) -> bool:
    """Return whether a flagged path differs from its index entry."""
    candidate = repo_root / flagged.path
    if entry is None:
        return _path_exists(candidate)
    if not _path_exists(candidate):
        return flagged.tag.upper() != _SPARSE_INDEX_TAG
    if entry.mode == _INDEX_MODE_GITLINK:
        # An initialised submodule is verified recursively by the guard.
        return _gitlink_path_differs(candidate, entry, git=git)
    if entry.mode == _INDEX_MODE_SYMLINK:
        return _symlink_differs(candidate, entry, git=git)
    if candidate.is_symlink() or not candidate.is_file():
        return True
    return _regular_file_differs(candidate, entry, git=git)


def _raise_unverifiable(count: int, subject: str, action: str) -> typ.Never:
    """Raise for paths whose names cannot be represented faithfully."""
    message = (
        f"Workspace has {count} {subject} whose names are not valid UTF-8; "
        f"lading cannot verify them safely. {action} or use --no-forbid-dirty "
        "(PublishOptions(allow_dirty=True)) when the dirty state is deliberate."
    )
    LOGGER.error(message)
    raise PublishPreflightError(message)


def _initialized_submodules(
    workspace_root: Path, *, git: _GuardGit
) -> tuple[Path, ...]:
    """Return initialized submodule directories for ``workspace_root``.

    Returns
    -------
    tuple[Path, ...]
        Repository-root-relative submodule directories whose checkout exists,
        sorted for deterministic recursion.
    """
    repo_root = _repository_root(workspace_root, git=git)
    exit_code, stdout, stderr = git.run(("git", "ls-files", "-s", "-z"), repo_root)
    if exit_code != 0:
        _raise_git_failure("git ls-files --stage", stdout, stderr)
    gitlinks = {
        path: entry
        for path, entry in _index_entries(stdout).items()
        if entry.mode == _INDEX_MODE_GITLINK
    }
    unverifiable = sum(_REPLACEMENT_CHARACTER in path for path in gitlinks)
    if unverifiable:
        _raise_unverifiable(unverifiable, "submodule path(s)", "Rename the submodule")
    return tuple(
        sorted(
            candidate
            for path in gitlinks
            if (candidate := _submodule_candidate(repo_root, path)) is not None
        )
    )


def _is_non_directory(candidate: Path) -> bool:
    """Return whether ``candidate`` exists but is not a directory."""
    return candidate.is_symlink() or (candidate.exists() and not candidate.is_dir())


def _submodule_candidate(repo_root: Path, path: str) -> Path | None:
    """Return a verifiable submodule directory, or ``None`` when empty."""
    candidate = repo_root / path
    if _is_non_directory(candidate):
        message = (
            f"Submodule path {candidate} is not a directory; lading cannot "
            "verify it safely. Remove it, or use --no-forbid-dirty "
            "(PublishOptions(allow_dirty=True)) when the dirty state is "
            "deliberate."
        )
        LOGGER.error(message)
        raise PublishPreflightError(message)
    if (candidate / ".git").exists():
        return candidate
    if candidate.is_dir() and any(candidate.iterdir()):
        message = (
            f"Submodule {candidate} has content but no Git directory; "
            "lading cannot verify it safely. Commit or remove it, or use "
            "--no-forbid-dirty (PublishOptions(allow_dirty=True)) when the "
            "dirty state is deliberate."
        )
        LOGGER.error(message)
        raise PublishPreflightError(message)
    return None


def _raise_unverifiable_index(count: int) -> typ.Never:
    """Raise for flagged paths whose names cannot be represented faithfully."""
    _raise_unverifiable(count, "index-flagged path(s)", "Clear the flags")


def _hidden_index_changes(workspace_root: Path, *, git: _GuardGit) -> tuple[str, ...]:
    """Return tracked files whose index flags hide working-tree changes.

    Returns
    -------
    tuple[str, ...]
        Repository-relative paths marked ``assume-unchanged`` or
        ``skip-worktree`` that differ from their stage-zero entry in content,
        executable bit, type, or existence. A ``skip-worktree`` path absent
        from the working tree belongs to a sparse checkout and is not
        reported.
    """
    repo_root = _repository_root(workspace_root, git=git)
    exit_code, stdout, stderr = git.run(("git", "ls-files", "-v", "-z"), repo_root)
    if exit_code != 0:
        _raise_git_failure("git ls-files", stdout, stderr)
    flagged = _flagged_index_paths(stdout)
    if not flagged:
        return ()
    unverifiable = sum(_REPLACEMENT_CHARACTER in item.path for item in flagged)
    if unverifiable:
        _raise_unverifiable_index(unverifiable)
    exit_code, stdout, stderr = git.run(("git", "ls-files", "-s", "-z"), repo_root)
    if exit_code != 0:
        _raise_git_failure("git ls-files --stage", stdout, stderr)
    entries = _index_entries(stdout)
    return tuple(
        item.path
        for item in flagged
        if _flagged_path_differs(repo_root, item, entries.get(item.path), git=git)
    )


def _hidden_index_message(paths: cabc.Sequence[str]) -> str:
    """Return the bounded report for changes hidden by index flags."""
    return _bounded_report(
        _HIDDEN_INDEX_ADVICE, _HIDDEN_INDEX_HEADER, paths, render=str
    )


def _raise_git_failure(label: str, stdout: str, stderr: str) -> typ.Never:
    """Raise ``PublishPreflightError`` with Git's diagnostic."""
    message = append_detail(
        f"Failed to verify workspace state with {label}",
        command_detail(stdout, stderr),
    )
    LOGGER.error(message)
    raise PublishPreflightError(message)


__all__ = [
    "_GuardGit",
    "_hidden_index_changes",
    "_hidden_index_message",
    "_initialized_submodules",
    "_scrubbed_environment",
]
