"""Integration tests for lockfile discovery against real git repositories.

Issue #79: these tests exercise :func:`discover_tracked_lockfiles` through
the real subprocess runner and real temporary directories, without stubbing
the internals, so the git and filesystem integrations are covered rather
than mocked layouts.
"""

import shutil
from pathlib import Path

import pytest

from lading.commands import lockfile
from lading.runtime import subprocess_runner
from tests.helpers import test_commands
from tests.helpers.cwd import chdir_for_test

pytestmark = pytest.mark.timeout(60)


def _git(repo: Path, *args: str) -> None:
    """Run a git command in ``repo`` and fail loudly on error."""
    git = shutil.which("git")
    assert git is not None, "lockfile discovery needs Git on the parent PATH"
    test_commands.run_checked(
        [str(Path(git).absolute()), *args],
        cwd=repo,
        env={
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": "/usr/bin:/bin",
            "HOME": str(repo),
        },
    )


def _init_repo(repo: Path) -> None:
    """Initialise a git repository with deterministic identity settings."""
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--quiet")


def _add_crate(repo: Path, relative: str, *, with_manifest: bool = True) -> Path:
    """Create a crate directory with a Cargo.lock (and optional manifest)."""
    crate_dir = repo / relative if relative else repo
    crate_dir.mkdir(parents=True, exist_ok=True)
    lock = crate_dir / "Cargo.lock"
    lock.write_text("# lock\n", encoding="utf-8")
    if with_manifest:
        (crate_dir / "Cargo.toml").write_text(
            '[package]\nname = "x"\nversion = "0.1.0"\n', encoding="utf-8"
        )
    return lock


def test_discovery_returns_tracked_lockfiles_with_manifests(tmp_path: Path) -> None:
    """Tracked lockfiles with adjacent manifests are discovered for real."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    root_lock = _add_crate(repo, "")
    nested_lock = _add_crate(repo, "crates/alpha")
    _add_crate(repo, "no-manifest", with_manifest=False)
    target_lock = _add_crate(repo, "target/debug")
    _git(repo, "add", "-A")

    result = lockfile.discover_tracked_lockfiles(repo, subprocess_runner)

    assert set(result) == {root_lock, nested_lock}, (
        f"discovery should return exactly the tracked lockfiles with adjacent "
        f"manifests; got {sorted(result)}"
    )
    assert target_lock not in result, (
        f"lockfiles under target/ must be excluded; got {sorted(result)}"
    )


def test_discovery_ignores_untracked_lockfiles(tmp_path: Path) -> None:
    """Lockfiles not in the git index are not discovered."""
    repo = tmp_path / "repo"
    _init_repo(repo)
    tracked = _add_crate(repo, "tracked")
    _git(repo, "add", "tracked")
    untracked = _add_crate(repo, "untracked")

    result = lockfile.discover_tracked_lockfiles(repo, subprocess_runner)

    assert tracked in result, f"tracked lockfile missing from {sorted(result)}"
    assert untracked not in result, (
        f"untracked lockfile must not be discovered; got {sorted(result)}"
    )


def test_discovery_raises_for_non_git_directory(tmp_path: Path) -> None:
    """A plain directory raises the typed not-a-repository error."""
    workspace = tmp_path / "plain"
    _add_crate(workspace, "")

    with pytest.raises(lockfile.NotAGitRepositoryError):
        lockfile.discover_tracked_lockfiles(workspace, subprocess_runner)


@pytest.mark.parametrize("relative", [False, True])
def test_git_binding_precedes_child_path_restriction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, relative: bool
) -> None:
    """A Git installation outside the child's path still gets the isolated path."""
    chdir_for_test(monkeypatch, tmp_path)
    tools = tmp_path / "tools"
    tools.mkdir()
    git = tools / "git"
    git.write_text('#!/bin/sh\nprintf "%s" "$PATH" > observed-path\n', encoding="utf-8")
    git.chmod(0o700)
    search = tools.name if relative else str(tools)
    monkeypatch.setenv("PATH", search)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "--version")
    observed = repo / "observed-path"
    assert observed.exists(), "the fixture bypassed the selected Git installation"
    assert observed.read_text(encoding="utf-8") == "/usr/bin:/bin", (
        "unexpected child PATH"
    )
