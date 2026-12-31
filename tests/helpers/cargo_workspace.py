"""Real Cargo and Git workspace helpers for behavioural publish tests.

The publish step definitions use these where a fake runner would not do:
staging and packaging read real manifests, lockfiles and Git metadata. The
command doubles that need no Cargo live in
:mod:`tests.helpers.publish_digests`.

- :func:`run_command` runs a fixture command and returns its result.
- :func:`run_checked` does the same and fails the test if the command fails.
- :func:`commit_all` commits a fixture tree under a throwaway identity.
- :func:`write_member` writes one library member and its README.
- :func:`warm_cargo_home` pays Cargo's first-use cost outside a timed test.
- :func:`create_adopting_workspace` builds a locked, committed workspace in
  which one member adopts the workspace README.
"""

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


def warm_cargo_home(home: Path, scratch: Path) -> None:
    """Create the state Cargo writes on first use of an empty ``CARGO_HOME``.

    The first command in a new home creates its cache-tracking database and
    syncs it to disk, which takes seconds on a busy volume. Running one command
    here, offline and on a crate without dependencies, keeps that out of the
    tests that share the home.

    Raises
    ------
    AssertionError
        If Cargo cannot initialize the home.
    """
    package = scratch / "warm-up"
    (package / "src").mkdir(parents=True)
    (package / "src" / "lib.rs").write_text("", encoding="utf-8")
    (package / "Cargo.toml").write_text(
        '[package]\nname = "warm-up"\nversion = "0.1.0"\nedition = "2021"\n',
        encoding="utf-8",
    )
    completed = run_command(
        ("cargo", "generate-lockfile", "--offline"),
        package,
        {"CARGO_HOME": str(home)},
    )
    if completed.returncode != 0:
        message = f"warming {home} failed: {completed.stderr}"
        raise AssertionError(message)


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
