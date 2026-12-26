"""Real Cargo and Git workspaces for behavioural publish tests."""

import os
import subprocess
import typing as typ

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path


def run_command(
    argv: cabc.Sequence[str],
    cwd: Path,
    env: cabc.Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a fixture command and capture its output."""
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv from the test
        tuple(argv),
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def run_checked(cwd: Path, *argv: str) -> str:
    """Run a fixture command that must succeed and return its output."""
    completed = run_command(argv, cwd)
    if completed.returncode != 0:
        message = f"{argv} failed: {completed.stderr}"
        raise AssertionError(message)
    return completed.stdout


def commit_all(root: Path, message: str) -> None:
    """Stage everything in ``root`` and commit it with a fixture identity."""
    run_checked(root, "git", "add", "--all")
    run_checked(
        root,
        "git",
        "-c",
        "user.name=test",
        "-c",
        "user.email=test@example.com",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--quiet",
        f"--message={message}",
    )


def write_member(root: Path, name: str, readme_line: str, readme: str) -> None:
    """Write one library member and the README its manifest relies on."""
    member = root / name
    (member / "src").mkdir(parents=True)
    (member / "src" / "lib.rs").write_text("", encoding="utf-8")
    (member / readme).write_text(f"# {name}\n", encoding="utf-8")
    (member / "Cargo.toml").write_text(
        f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2021"\n'
        f'license = "ISC"\ndescription = "fixture"\n{readme_line}\n',
        encoding="utf-8",
    )


def create_adopting_workspace(root: Path) -> None:
    """Create, lock and commit a workspace with one README-adopting member.

    ``adopter`` inherits the workspace README and holds an adopted copy;
    ``own`` names its own. Neither depends on the other.
    """
    root.mkdir()
    (root / "Cargo.toml").write_text(
        '[workspace]\nmembers = ["adopter", "own"]\nresolver = "2"\n'
        '[workspace.package]\nreadme = "README.md"\n',
        encoding="utf-8",
    )
    (root / "README.md").write_text("# workspace\n", encoding="utf-8")
    # A source-tree `cargo package` control writes its build output here.
    (root / ".gitignore").write_text("target/\n", encoding="utf-8")
    write_member(root, "adopter", "readme.workspace = true", "README.md")
    write_member(root, "own", 'readme = "OWN.md"', "OWN.md")
    run_checked(root, "cargo", "generate-lockfile")
    run_checked(root, "git", "init", "--quiet")
    commit_all(root, "fixture")
