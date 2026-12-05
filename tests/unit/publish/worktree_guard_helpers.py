"""Shared runners and command constants for working-tree guard tests."""

import collections.abc as cabc
import os
import shutil
import subprocess
import typing as typ
from pathlib import Path

if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls


CallRecord = tuple[tuple[str, ...], Path | None, cabc.Mapping[str, str] | None, bool]

_STATUS_COMMAND = (
    "git",
    "status",
    "--porcelain=v1",
    "-z",
    "--untracked-files=normal",
    "--ignore-submodules=none",
)
_REV_PARSE_COMMAND = ("git", "rev-parse", "--show-toplevel")
_FLAGGED_COMMAND = ("git", "ls-files", "-v", "-z")
_INDEX_COMMAND = ("git", "ls-files", "-s", "-z")


def _dispatch_runner(
    responses: dict[tuple[str, ...], tuple[int, str, str]],
    *,
    calls: list[CallRecord] | None = None,
) -> cabc.Callable[..., tuple[int, str, str]]:
    """Return a runner keyed by the exact command tuple."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return the scripted response, defaulting to success."""
        echo_stdout = True if controls is None else controls.echo_stdout
        if calls is not None:
            calls.append((tuple(command), cwd, env, echo_stdout))
        return responses.get(tuple(command), (0, "", ""))

    return runner


def _repo_responses(
    repo_root: Path,
    *,
    flagged: str,
    entries: str = "",
    extra: dict[tuple[str, ...], tuple[int, str, str]] | None = None,
) -> dict[tuple[str, ...], tuple[int, str, str]]:
    """Return the standard repository-probe responses for one guard test."""
    responses: dict[tuple[str, ...], tuple[int, str, str]] = {
        _STATUS_COMMAND: (0, "", ""),
        _REV_PARSE_COMMAND: (0, str(repo_root), ""),
        _FLAGGED_COMMAND: (0, flagged, ""),
        _INDEX_COMMAND: (0, entries, ""),
    }
    if extra is not None:
        responses.update(extra)
    return responses


_GIT_EXECUTABLE = shutil.which("git")


def _run_git(repo: Path, *args: str) -> None:
    """Run a git command in ``repo`` and fail on a non-zero exit."""
    git = _GIT_EXECUTABLE
    if git is None:
        message = "git must be installed for the guard tests"
        raise RuntimeError(message)
    env = dict(os.environ)
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_COMMON_DIR",
    ):
        env.pop(name, None)
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - explicit argv list
        [git, *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(repo: Path) -> None:
    """Initialise a Git repository with a test identity."""
    _run_git(repo, "init", "-q")
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "user.email", "test@example.invalid")


__all__ = [
    "_FLAGGED_COMMAND",
    "_INDEX_COMMAND",
    "_REV_PARSE_COMMAND",
    "_STATUS_COMMAND",
    "CallRecord",
    "_dispatch_runner",
    "_init_repo",
    "_repo_responses",
    "_run_git",
]
