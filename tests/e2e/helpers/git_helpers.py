"""Real Git helpers for end-to-end tests.

Git runs through the test-only cuprum catalogue in
:mod:`tests.helpers.test_commands`, so fixture setup shares the boundary
production uses without adding ``git`` to lading's own catalogue.
"""

import shutil
import typing as typ
from contextlib import suppress

from tests.helpers import test_commands

if typ.TYPE_CHECKING:  # pragma: no cover
    from pathlib import Path


class GitCommandError(RuntimeError):
    """Raised when a git subprocess returns a non-zero exit status."""

    def __init__(
        self,
        command: tuple[str, ...],
        exit_code: int,
        stdout: str,
        stderr: str,
    ) -> None:
        """Format a descriptive error message for the failing git command."""
        rendered = " ".join(("git", *command))
        detail = (stderr or stdout).strip()
        message = f"{rendered} failed with exit code {exit_code}"
        if detail:
            message = f"{message}: {detail}"
        super().__init__(message)
        self.command = command
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


def _run_git_checked(repo_path: Path, *args: str) -> tuple[str, str]:
    """Run ``git`` and raise :class:`GitCommandError` on a non-zero exit."""
    exit_code, stdout, stderr = _run_git(repo_path, *args)
    if exit_code != 0:
        raise GitCommandError(tuple(args), exit_code, stdout, stderr)
    return stdout, stderr


def _run_git(repo_path: Path, *args: str) -> tuple[int, str, str]:
    """Run ``git`` in *repo_path* and return ``(exit_code, stdout, stderr)``."""
    result = test_commands.run(["git", *args], cwd=repo_path)
    return result.exit_code, result.stdout, result.stderr


def git_init(repo_path: Path) -> None:
    """Initialise a git repository at ``repo_path``."""
    _run_git_checked(repo_path, "init")


def git_config_user(repo_path: Path) -> None:
    """Set local user.name/user.email so commits succeed in ephemeral repos."""
    _run_git_checked(repo_path, "config", "user.email", "e2e@example.invalid")
    _run_git_checked(repo_path, "config", "user.name", "Lading E2E")


def git_add_all(repo_path: Path) -> None:
    """Stage all changes in ``repo_path``."""
    _run_git_checked(repo_path, "add", "-A")


def git_commit(repo_path: Path, message: str) -> None:
    """Commit staged changes in ``repo_path``."""
    _run_git_checked(repo_path, "commit", "-m", message)


def git_mv(repo_path: Path, source: str, destination: str) -> None:
    """Move ``source`` to ``destination`` and stage the rename."""
    _run_git_checked(repo_path, "mv", source, destination)


def git_update_index_flag(repo_path: Path, flag: str, path: str) -> None:
    """Set an index flag such as ``assume-unchanged`` on ``path``."""
    _run_git_checked(repo_path, "update-index", f"--{flag}", path)


def git_status_porcelain(repo_path: Path) -> str:
    """Return `git status --porcelain` output.

    Parameters
    ----------
    repo_path : Path
        Path to the Git repository to inspect.

    Returns
    -------
    str
        Porcelain status output for the repository.

    Examples
    --------
    >>> import tempfile
    >>> from pathlib import Path
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     repo = Path(tmp)
    ...     git_init(repo)
    ...     git_status_porcelain(repo)
    ''
    """
    stdout, _stderr = _run_git_checked(repo_path, "status", "--porcelain")
    return stdout


def git_is_clean(repo_path: Path) -> bool:
    """Return ``True`` when git reports no uncommitted changes.

    Parameters
    ----------
    repo_path : Path
        Path to the Git repository to inspect.

    Returns
    -------
    bool
        ``True`` when the working tree has no pending changes.

    Examples
    --------
    >>> import tempfile
    >>> from pathlib import Path
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     repo = Path(tmp)
    ...     git_init(repo)
    ...     git_is_clean(repo)
    True
    """
    return not git_status_porcelain(repo_path).strip()


def rmtree(path: Path) -> None:
    """Remove ``path`` recursively, ignoring missing paths."""
    with suppress(FileNotFoundError):
        shutil.rmtree(path)
