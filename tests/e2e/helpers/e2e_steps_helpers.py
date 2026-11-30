"""Shared helpers for pytest-bdd end-to-end steps."""

import collections.abc as cabc
import json
import os
import shutil
import subprocess
import sys
import tempfile
import typing as typ
from pathlib import Path

from tomlkit.items import InlineTable, Item, Table

if typ.TYPE_CHECKING:  # pragma: no cover
    from cmd_mox import CmdMox

    from tests.e2e.helpers import workspace_builder


class _CliRunResult(typ.TypedDict):
    """Captured result of an end-to-end ``lading`` CLI invocation."""

    command: list[str]
    returncode: int
    stdout: str
    stderr: str
    workspace_root: Path


class E2EExpectationError(AssertionError):
    """Raised when an end-to-end test expectation is violated."""

    @classmethod
    def unsupported_fixture_version(cls, version: str) -> E2EExpectationError:
        """Return an error for unsupported fixture versions.

        Parameters
        ----------
        version : str
            The unsupported fixture version that was requested.

        Returns
        -------
        E2EExpectationError
            The error describing the unsupported version.

        Examples
        --------
        >>> err = E2EExpectationError.unsupported_fixture_version("9.9.9")
        >>> "9.9.9" in str(err)
        True
        """
        return cls(f"E2E fixture currently supports version 0.1.0 only (got {version})")

    @classmethod
    def dependency_entry_not_string(cls, entry: object) -> E2EExpectationError:
        """Return an error when a TOML dependency entry is not a string version.

        Parameters
        ----------
        entry : object
            The TOML dependency entry that was not a version string.

        Returns
        -------
        E2EExpectationError
            The error describing the offending entry.

        Examples
        --------
        >>> err = E2EExpectationError.dependency_entry_not_string(None)
        >>> "not a version string" in str(err)
        True
        """
        return cls(f"Dependency entry is not a version string: {entry!r}")

    @classmethod
    def args_prefix_mismatch(
        cls,
        label: str,
        expected_prefixes: tuple[tuple[str, ...], ...],
        args: tuple[str, ...],
    ) -> E2EExpectationError:
        """Return an error when recorded args do not match the expected prefix(es).

        Parameters
        ----------
        label : str
            The command label whose recorded arguments were checked.
        expected_prefixes : tuple[tuple[str, ...], ...]
            The accepted argument prefixes.
        args : tuple[str, ...]
            The recorded arguments that failed to match a prefix.

        Returns
        -------
        E2EExpectationError
            The error describing the mismatched args.

        Examples
        --------
        >>> err = E2EExpectationError.args_prefix_mismatch(
        ...     "cargo::check", (("--workspace",),), ("--all",)
        ... )
        >>> "cargo::check" in str(err)
        True
        """
        expected = ", ".join(repr(prefix) for prefix in expected_prefixes)
        return cls(f"{label} expected args prefix in ({expected}), got {args!r}")

    @classmethod
    def target_dir_missing(
        cls, label: str, args: tuple[str, ...]
    ) -> E2EExpectationError:
        """Return an error when the pre-flight target dir flag is missing.

        Parameters
        ----------
        label : str
            The command label whose recorded arguments were checked.
        args : tuple[str, ...]
            The recorded arguments lacking the flag.

        Returns
        -------
        E2EExpectationError
            The error describing the missing flag.

        Examples
        --------
        >>> err = E2EExpectationError.target_dir_missing(
        ...     "cargo::check", ("--workspace",)
        ... )
        >>> "--target-dir=" in str(err)
        True
        """
        return cls(f"{label} expected --target-dir=... in args, got {args!r}")

    @classmethod
    def staging_root_missing(cls) -> E2EExpectationError:
        """Return an error when publish output lacks the staging root line.

        Returns
        -------
        E2EExpectationError
            The error describing the missing staging root.

        Examples
        --------
        >>> err = E2EExpectationError.staging_root_missing()
        >>> "staging root" in str(err)
        True
        """
        return cls("publish output did not include staging root")


def _isolated_cargo_environment() -> tuple[dict[str, str], Path]:
    """Return a child environment with fake credentials and its Cargo home.

    A live publish resolves registry credentials before the pre-flight, so a
    host token must not leak into a scenario and an absent host token must not
    fail an unrelated scenario. Every registry variable the parent process
    holds is dropped and ``CARGO_HOME`` points at a temporary directory
    holding a token file.

    Returns
    -------
    tuple[dict[str, str], Path]
        The child process environment and the temporary Cargo home that the
        caller must remove.
    """
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("CARGO_REGISTRY_", "CARGO_REGISTRIES_"))
    }
    cargo_home = Path(tempfile.mkdtemp(prefix="lading-e2e-cargo-home-"))
    (cargo_home / "credentials.toml").write_text(
        '[registry]\ntoken = "e2e-test-token"\n', encoding="utf-8"
    )
    environment["CARGO_HOME"] = str(cargo_home)
    return environment, cargo_home


def run_child_process(
    repo_root: Path, *command: str
) -> subprocess.CompletedProcess[str]:
    """Run ``command`` in ``repo_root`` with the E2E child's environment.

    The child receives an isolated ``CARGO_HOME`` holding a fake token and no
    registry variable inherited from this process. :func:`subprocess.run` is
    used rather than Plumbum because Plumbum 2.x merges the caller's ``env``
    into its own snapshot of the parent environment; a host
    ``CARGO_REGISTRY_TOKEN`` would then survive the filtering that keeps the
    fixture deterministic.

    Parameters
    ----------
    repo_root : Path
        Directory used as the child's working directory.
    *command : str
        The program and its arguments.

    Returns
    -------
    subprocess.CompletedProcess[str]
        The completed process, including its captured streams.

    Examples
    --------
    >>> completed = run_child_process(  # doctest: +SKIP
    ...     repo_root, sys.executable, "-c", "print('hi')"
    ... )
    >>> completed.stdout.strip()  # doctest: +SKIP
    'hi'
    """
    environment, cargo_home = _isolated_cargo_environment()
    try:
        return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - explicit shell-free argv list
            list(command),
            check=False,
            cwd=str(repo_root),
            env=environment,
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(cargo_home, ignore_errors=True)


def _cli_command(workspace_root: Path, args: cabc.Sequence[str]) -> list[str]:
    """Return the argv that runs the CLI against ``workspace_root``."""
    return [
        sys.executable,
        "-m",
        "lading.cli",
        "--workspace-root",
        str(workspace_root),
        *args,
    ]


def run_cli(repo_root: Path, workspace_root: Path, *args: str) -> _CliRunResult:
    """Execute the lading CLI module and capture the result.

    Parameters
    ----------
    repo_root : Path
        Repository root used as the subprocess working directory.
    workspace_root : Path
        Workspace root passed to the CLI via ``--workspace-root``.
    *args : str
        Additional command-line arguments forwarded to ``lading.cli``.

    Returns
    -------
    _CliRunResult
        The command line, return code, captured stdout and stderr, and the
        workspace root.

    Notes
    -----
    The child runs with an isolated ``CARGO_HOME`` holding a fake token, so a
    live publish scenario resolves credentials without touching the host.

    Examples
    --------
    >>> result = run_cli(  # doctest: +SKIP
    ...     repo_root, workspace_root, "bump", "1.0.0"
    ... )
    >>> result["returncode"]  # doctest: +SKIP
    0
    """
    command = _cli_command(workspace_root, args)
    completed = run_child_process(repo_root, *command)
    return {
        "command": command,
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "workspace_root": workspace_root,
    }


def extract_dependency_requirement(entry: object) -> str:
    """Return a version requirement string from the manifest dependency entry.

    Parameters
    ----------
    entry : object
        The manifest dependency entry (string, item, or table) to inspect.

    Returns
    -------
    str
        The version requirement extracted from the entry.

    Raises
    ------
    E2EExpectationError
        Constructed by
        ``E2EExpectationError.dependency_entry_not_string(entry)`` when the
        entry is neither a version string nor a table containing one.

    Examples
    --------
    A plain version string entry::

        >>> extract_dependency_requirement("1.2.3")
        '1.2.3'

    A table entry carrying a version key::

        >>> import tomlkit
        >>> doc = tomlkit.parse('dep = { version = "2.0.0" }')
        >>> extract_dependency_requirement(doc["dep"])
        '2.0.0'
    """
    match entry:
        case Item() as item if isinstance(item.value, str):
            return item.value
        case str() as value:
            return value
        case InlineTable() | Table() as table:
            return extract_dependency_requirement(table.get("version"))
        case _:
            raise E2EExpectationError.dependency_entry_not_string(entry)


def stub_cargo_metadata(
    cmd_mox: CmdMox, workspace: workspace_builder.NonTrivialWorkspace
) -> None:
    """Stub `cargo metadata` so the CLI can construct its workspace model."""
    from tests.helpers.workspace_helpers import stub_cargo_metadata

    stub_cargo_metadata(cmd_mox, json.dumps(dict(workspace.cargo_metadata_payload)))
    cmd_mox.stub("cargo::update").with_args(
        "--workspace",
        "--manifest-path",
        str(workspace.root / "Cargo.toml"),
    ).returns(exit_code=0, stdout="", stderr="").any_order()


def find_staging_root(stdout: str) -> Path:
    r"""Parse the publish CLI output and return the staging root directory.

    Parameters
    ----------
    stdout : str
        The captured publish CLI standard output to parse.

    Returns
    -------
    Path
        The staging root directory parsed from the output.

    Raises
    ------
    E2EExpectationError
        Constructed by ``E2EExpectationError.staging_root_missing()`` when the
        output contains no staging-root line.

    Examples
    --------
    >>> str(find_staging_root("Staged workspace at: /tmp/x\n"))
    '/tmp/x'
    """
    for line in stdout.splitlines():
        if line.startswith("Staged workspace at: "):
            return Path(line.partition(": ")[2].strip())
    raise E2EExpectationError.staging_root_missing()


def filter_records(
    publish_spies: dict[str, typ.Any], label: str
) -> list[tuple[str, tuple[str, ...], dict[str, str]]]:
    """Return invocation records matching the given label.

    Parameters
    ----------
    publish_spies : dict[str, typ.Any]
        The recorded cargo invocation spies keyed by command name.
    label : str
        The command label to filter invocation records by.

    Returns
    -------
    list[tuple[str, tuple[str, ...], dict[str, str]]]
        The invocation records whose label matches.

    Examples
    --------
    >>> spies = {
    ...     "records": [
    ...         ("cargo::check", ("--workspace",), {}),
    ...         ("cargo::publish", ("--dry-run",), {}),
    ...     ]
    ... }
    >>> filter_records(spies, "cargo::publish")
    [('cargo::publish', ('--dry-run',), {})]
    """
    return [record for record in publish_spies["records"] if record[0] == label]


def run_lading_in_e2e_workspace(
    repo_root: Path,
    e2e_state: dict[str, typ.Any],
    *args: str,
) -> _CliRunResult:
    """Run the lading CLI against the E2E workspace and capture the result."""
    workspace: workspace_builder.NonTrivialWorkspace = e2e_state["workspace"]
    return run_cli(repo_root, workspace.root, *args)
