"""Working-tree cleanliness guard for the publish command.

The guard rejects an irreversible live publication from uncommitted changes.
It parses one
``git status --porcelain=v1 -z --untracked-files=normal
--ignore-submodules=none`` snapshot, reports a bounded, rename-aware list of
dirty paths, and raises
:class:`~lading.commands.publish_errors.PublishPreflightError` so the publish
command fails before packaging or uploading anything.

Index-flag hiding is a separate concern in
:mod:`lading.commands.publish_worktree_index`: a clean status snapshot is
followed by a repository-wide comparison of ``assume-unchanged`` and
``skip-worktree`` paths with their stage-zero entries.

A visible path whose decoded name contains the UTF-8 replacement character is
not listed lossily. The guard fails closed and asks the operator to rename the
path or use the explicit opt-out, because the string-based command runner
cannot distinguish invalid bytes from a literal replacement character.

The publish command decides whether the guard runs. The library default,
``PublishOptions.allow_dirty = True``, keeps direct callers permissive; the CLI
forbids a dirty tree in live mode and permits one in dry runs, where
rehearsing uncommitted work is useful.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_worktree_index import (
    _GuardGit,
    _hidden_index_changes,
    _hidden_index_message,
    _initialized_submodules,
    _scrubbed_environment,
)
from lading.commands.publish_worktree_report import _bounded_report
from lading.utils.process import append_detail, command_detail

if typ.TYPE_CHECKING:
    from lading.runtime import CommandRunner

LOGGER = logging.getLogger(__name__)

# Two porcelain status columns, a separating space, then the path. The NUL
# delimiter lets a path contain spaces without ambiguity.
_STATUS_WIDTH = 2
_PATH_OFFSET = _STATUS_WIDTH + 1

_DIRTY_WORKTREE_ADVICE = (
    "Workspace has uncommitted changes; commit or stash them before publishing, "
    "or use --no-forbid-dirty (PublishOptions(allow_dirty=True)) when the dirty "
    "state is deliberate."
)
_DIRTY_PATH_HEADER = "Dirty paths (relative to the repository root):"
_UNVERIFIABLE_PATH_MESSAGE = (
    "Workspace has uncommitted changes whose paths are not valid UTF-8; "
    "lading cannot report them faithfully. Rename the paths or use "
    "--no-forbid-dirty (PublishOptions(allow_dirty=True)) when the dirty "
    "state is deliberate."
)
_REPLACEMENT_CHARACTER = "\ufffd"


@dc.dataclass(frozen=True, slots=True)
class _DirtyPath:
    """One porcelain status record and the path it names.

    Parameters
    ----------
    status : str
        The two porcelain status columns, such as ``" M"`` or ``"??"``.
    path : str
        The path the record names, relative to the repository root.
    source : str | None
        The original path for a rename or copy, or :data:`None`.
    """

    status: str
    path: str
    source: str | None = None


def _is_rename_or_copy(status: str) -> bool:
    """Return whether a porcelain status column records a rename or copy."""
    return "R" in status or "C" in status


def _parse_dirty_paths(stdout: str) -> tuple[_DirtyPath, ...]:
    """Parse NUL-delimited porcelain v1 records into dirty-path entries.

    Returns
    -------
    tuple[_DirtyPath, ...]
        One entry per status record, with rename and copy sources attached.

    Examples
    --------
    >>> records = " M Cargo.toml" + chr(0)
    >>> [entry.path for entry in _parse_dirty_paths(records)]
    ['Cargo.toml']
    >>> records = "R  new.rs" + chr(0) + "old.rs" + chr(0)
    >>> entry = _parse_dirty_paths(records)[0]
    >>> entry.source, entry.path
    ('old.rs', 'new.rs')
    """
    records = iter(stdout.split("\0"))
    entries: list[_DirtyPath] = []
    for record in records:
        if not record:
            continue
        status = record[:_STATUS_WIDTH]
        path = record[_PATH_OFFSET:]
        source = next(records, None) if _is_rename_or_copy(status) else None
        entries.append(_DirtyPath(status=status, path=path, source=source))
    return tuple(entries)


def _format_dirty_path(entry: _DirtyPath) -> str:
    """Render one status record for the operator-facing report.

    Returns
    -------
    str
        ``STATUS path``, or ``STATUS old -> new`` for a rename or copy.

    Examples
    --------
    >>> print(_format_dirty_path(_DirtyPath(" M", "Cargo.toml")))
     M Cargo.toml
    >>> print(_format_dirty_path(_DirtyPath("R ", "new.rs", source="old.rs")))
    R  old.rs -> new.rs
    """
    if entry.source is None:
        return f"{entry.status} {entry.path}"
    return f"{entry.status} {entry.source} -> {entry.path}"


def _dirty_worktree_message(entries: cabc.Sequence[_DirtyPath]) -> str:
    """Return the bounded, operator-facing dirty-worktree report."""
    return _bounded_report(
        _DIRTY_WORKTREE_ADVICE,
        _DIRTY_PATH_HEADER,
        entries,
        render=_format_dirty_path,
    )


def _has_unrepresentable_path(entries: cabc.Sequence[_DirtyPath]) -> bool:
    """Return whether a parsed path contains a UTF-8 replacement character."""
    return any(
        _REPLACEMENT_CHARACTER in text
        for entry in entries
        for text in (entry.path, entry.source or "")
    )


def _raise_status_failure(stdout: str, stderr: str) -> typ.Never:
    """Raise for a failed status probe with Git's diagnostic."""
    # Derive the detail once: it is both inspected (to choose the base
    # message) and appended, so re-deriving via with_detail would repeat
    # command_detail's work.
    detail = command_detail(stdout, stderr)
    base_message = (
        "Failed to verify workspace state; is this a git repository?"
        if "not a git repository" in detail.lower()
        else "Failed to verify workspace state with git status"
    )
    message = append_detail(base_message, detail)
    LOGGER.error(message)
    raise PublishPreflightError(message)


def _raise_dirty_entries(entries: cabc.Sequence[_DirtyPath]) -> typ.Never:
    """Raise for a dirty status snapshot."""
    message = (
        _UNVERIFIABLE_PATH_MESSAGE
        if _has_unrepresentable_path(entries)
        else _dirty_worktree_message(entries)
    )
    LOGGER.error(message)
    raise PublishPreflightError(message)


def _verify_submodules(
    workspace_root: Path,
    *,
    runner: CommandRunner,
    env: cabc.Mapping[str, str] | None,
) -> None:
    """Recursively verify initialized submodules."""
    git = _GuardGit(runner=runner, env=_scrubbed_environment(env))
    for submodule in _initialized_submodules(workspace_root, git=git):
        try:
            _verify_clean_working_tree(submodule, runner=runner, env=env)
        except PublishPreflightError as exc:
            message = f"Submodule {submodule}: {exc}"
            raise PublishPreflightError(message) from exc


def _verify_clean_working_tree(
    workspace_root: Path,
    *,
    runner: CommandRunner,
    env: cabc.Mapping[str, str] | None = None,
) -> None:
    """Raise when ``workspace_root`` has uncommitted changes."""
    git = _GuardGit(runner=runner, env=_scrubbed_environment(env))
    exit_code, stdout, stderr = git.run(
        (
            "git",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=normal",
            "--ignore-submodules=none",
        ),
        workspace_root,
    )
    if exit_code != 0:
        _raise_status_failure(stdout, stderr)
    entries = _parse_dirty_paths(stdout)
    if entries:
        _raise_dirty_entries(entries)
    hidden = _hidden_index_changes(workspace_root, git=git)
    if hidden:
        message = _hidden_index_message(hidden)
        LOGGER.error(message)
        raise PublishPreflightError(message)
    _verify_submodules(workspace_root, runner=runner, env=env)


__all__ = [
    "_DirtyPath",
    "_dirty_worktree_message",
    "_format_dirty_path",
    "_parse_dirty_paths",
    "_verify_clean_working_tree",
]
