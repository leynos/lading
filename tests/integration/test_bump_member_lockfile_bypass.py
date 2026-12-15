"""Integration tests for member lockfiles Cargo bypasses (issue #451).

A git-tracked ``Cargo.lock`` beside a workspace member is discovered, but Cargo
reports the outer workspace root for the member manifest, so regeneration
refreshes the root lockfile and leaves the member's own file untouched. These
tests exercise that against the real ``cargo`` and ``git`` binaries with an
isolated ``CARGO_HOME`` and offline networking, and pin the resulting bump
output.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from lading.commands import bump
from lading.commands.bump_lockfile_planning import (
    CargoBindings,
    plan_lockfiles,
)
from lading.workspace.confined_discovery import load_bump_workspace
from tests.helpers.workspace_builders import _make_config

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(
        shutil.which("cargo") is None or shutil.which("git") is None,
        reason="cargo and git are required for this test",
    ),
]

_CARGO_TOML = "Cargo.toml"
_GIT_EXECUTABLE = shutil.which("git") or "/usr/bin/git"
_STALE_VERSION = "0.1.0-beta4"


@pytest.fixture(autouse=True)
def _isolated_cargo(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Isolate Cargo state and refuse network access for every test."""
    monkeypatch.setenv("CARGO_HOME", str(tmp_path_factory.mktemp("cargo-home")))
    monkeypatch.setenv("CARGO_NET_OFFLINE", "true")
    monkeypatch.delenv("CARGO_RESOLVER_LOCKFILE_PATH", raising=False)


def _git(repo: Path, *args: str) -> None:
    """Run a git command in ``repo`` with a fixed test identity.

    ``PATH`` is inherited so a git installed outside ``/usr/bin`` (a Nix
    profile, for example) still resolves its helpers and hooks. ``HOME`` is
    pinned to ``repo`` so git cannot read the developer's configuration.
    """
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, fixture setup
        (_GIT_EXECUTABLE, *args),
        cwd=repo,
        check=True,
        capture_output=True,
        env={
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(repo),
        },
    )


def _write_package(directory: Path, name: str) -> None:
    """Write one library package beneath ``directory``."""
    (directory / "src").mkdir(parents=True, exist_ok=True)
    (directory / "src" / "lib.rs").write_text("", encoding="utf-8")
    (directory / _CARGO_TOML).write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n',
        encoding="utf-8",
    )


def _write_workspace(root: Path) -> Path:
    """Write a virtual workspace with one member and return the root manifest."""
    _write_package(root / "test_support", "test_support")
    root_manifest = root / _CARGO_TOML
    root_manifest.write_text(
        '[workspace]\nmembers = ["test_support"]\nresolver = "2"\n\n'
        '[workspace.package]\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    return root_manifest


def _write_stale_member_lockfile(root: Path) -> Path:
    """Write a committed snapshot lockfile beside the member and track it."""
    lockfile = root / "test_support" / "Cargo.lock"
    lockfile.write_text(
        'version = 3\n\n[[package]]\nname = "test_support"\n'
        f'version = "{_STALE_VERSION}"\n',
        encoding="utf-8",
    )
    return lockfile


def _init_git_repo(root: Path, *paths: Path) -> None:
    """Initialise ``root`` as a git repository and track ``paths``."""
    _git(root, "init", "--quiet")
    _git(root, "add", *(path.relative_to(root).as_posix() for path in paths))


def _committed_workspace(tmp_path: Path) -> tuple[Path, Path]:
    """Write, commit, and return the workspace root and member lockfile."""
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    _write_workspace(root)
    member_lockfile = _write_stale_member_lockfile(root)
    _init_git_repo(root, root / _CARGO_TOML, member_lockfile)
    return root, member_lockfile


def test_plan_reports_a_member_lockfile_as_bypassed(tmp_path: Path) -> None:
    """Planning names the tracked member lockfile and the lockfile Cargo reads."""
    root, member_lockfile = _committed_workspace(tmp_path)

    plan = plan_lockfiles(root, (), cargo=CargoBindings(environ={}))

    assert plan.lockfiles == (root / "Cargo.lock",), (
        "the member manifest must resolve to the root lockfile only"
    )
    assert [(entry.lockfile, entry.workspace_lockfile) for entry in plan.bypassed] == [
        (member_lockfile, root / "Cargo.lock")
    ], "the member lockfile must be reported as bypassed by the root lockfile"


def test_bump_names_the_bypassed_lockfile_and_leaves_it_stale(tmp_path: Path) -> None:
    """A live bump reports the bypassed file and Cargo leaves its version alone."""
    root, member_lockfile = _committed_workspace(tmp_path)
    workspace = load_bump_workspace(root)

    message = bump.run(
        root,
        "0.2.0",
        options=bump.BumpOptions(
            rebuild_lockfiles=True,
            configuration=_make_config(),
            workspace=workspace,
        ),
    )

    expected_line = (
        "- test_support/Cargo.lock "
        "(lockfile, not regenerated: member of the root workspace; "
        "Cargo reads Cargo.lock)"
    )
    assert expected_line in message.splitlines(), (
        f"the bump summary must name the bypassed lockfile; got:\n{message}"
    )
    assert "- Cargo.lock (lockfile)" in message.splitlines(), (
        "the regenerated root lockfile must still be listed"
    )
    assert f'version = "{_STALE_VERSION}"' in member_lockfile.read_text(
        encoding="utf-8"
    ), "Cargo must not have rewritten the bypassed member lockfile"
    assert (root / "Cargo.lock").exists(), (
        "the live bump must still create the root lockfile"
    )


def test_dry_run_also_names_the_bypassed_lockfile(tmp_path: Path) -> None:
    """A dry run reports the bypassed file without writing anything."""
    root, member_lockfile = _committed_workspace(tmp_path)
    workspace = load_bump_workspace(root)
    before = member_lockfile.read_text(encoding="utf-8")

    message = bump.run(
        root,
        "0.2.0",
        options=bump.BumpOptions(
            dry_run=True,
            rebuild_lockfiles=True,
            configuration=_make_config(),
            workspace=workspace,
        ),
    )

    assert "test_support/Cargo.lock (lockfile, not regenerated:" in message, (
        f"a dry run must name the bypassed lockfile; got:\n{message}"
    )
    assert member_lockfile.read_text(encoding="utf-8") == before, (
        "a dry run must not rewrite the bypassed lockfile"
    )
    assert not (root / "Cargo.lock").exists(), (
        "a dry run must not create the root lockfile"
    )


def test_a_standalone_nested_workspace_is_not_reported_as_bypassed(
    tmp_path: Path,
) -> None:
    """A nested standalone workspace keeps its own regenerated lockfile."""
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    _write_workspace(root)
    nested = root / "fixtures" / "nested"
    _write_package(nested, "nested")
    (nested / _CARGO_TOML).write_text(
        (nested / _CARGO_TOML).read_text(encoding="utf-8") + "\n[workspace]\n",
        encoding="utf-8",
    )
    nested_lockfile = nested / "Cargo.lock"
    nested_lockfile.write_text("version = 3\n", encoding="utf-8")
    _init_git_repo(root, root / _CARGO_TOML, nested / _CARGO_TOML, nested_lockfile)

    plan = plan_lockfiles(root, (), cargo=CargoBindings(environ={}))

    assert not plan.bypassed, (
        "a regenerated nested lockfile must never be reported as bypassed"
    )
    assert nested_lockfile in plan.lockfiles, (
        "the nested workspace lockfile must remain a regeneration destination"
    )
