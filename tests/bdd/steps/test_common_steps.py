"""Shared step implementations for CLI behaviour tests."""

import dataclasses as dc
import os
import shutil
import subprocess
import sys
import tempfile
import typing as typ
from pathlib import Path

from pytest_bdd import parsers, scenarios, then
from tomlkit.items import InlineTable, Item, Table

from lading.testing import toml_utils

from .cli_run_types import CliRunResult

_FEATURES_DIR = Path(__file__).resolve().parent.parent / "features"

scenarios(str(_FEATURES_DIR / "cli.feature"))
scenarios(str(_FEATURES_DIR / "bump.feature"))


def _write_test_credentials(cargo_home: Path) -> None:
    """Write the fake credentials a live publish scenario relies on."""
    (cargo_home / "credentials.toml").write_text(
        '[registry]\ntoken = "bdd-test-token"\n', encoding="utf-8"
    )


def _isolated_cargo_environment(
    *, include_credentials: bool = True
) -> tuple[dict[str, str], Path]:
    """Return a child environment with fake Cargo credentials and its home.

    A live publish resolves registry credentials before the pre-flight, so a
    host token must not leak into a scenario and an absent host token must not
    make unrelated scenarios fail. Every inherited registry variable is
    dropped and ``CARGO_HOME`` points at a temporary directory prepared by
    :func:`_write_test_credentials`. A scenario that needs missing
    credentials passes :data:`False` so the home stays empty.

    Returns
    -------
    tuple[dict[str, str], Path]
        The child process environment and the temporary Cargo home the caller
        must remove.
    """
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("CARGO_REGISTRY_", "CARGO_REGISTRIES_"))
    }
    cargo_home = Path(tempfile.mkdtemp(prefix="lading-bdd-cargo-home-"))
    if include_credentials:
        _write_test_credentials(cargo_home)
    environment["CARGO_HOME"] = str(cargo_home)
    return environment, cargo_home


def _run_cli(
    repo_root: Path,
    workspace_directory: Path,
    *command_args: str,
    include_credentials: bool = True,
) -> CliRunResult:
    """Run the CLI in a subprocess and capture its result."""
    environment, cargo_home = _isolated_cargo_environment(
        include_credentials=include_credentials
    )
    command = [
        sys.executable,
        "-m",
        "lading.cli",
        "--workspace-root",
        str(workspace_directory),
        *command_args,
    ]
    try:
        completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - explicit shell-free argv list
            command,
            check=False,
            cwd=str(repo_root),
            env=environment,
            capture_output=True,
            text=True,
        )
    finally:
        shutil.rmtree(cargo_home, ignore_errors=True)
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "workspace": workspace_directory.resolve(),
    }


@then(parsers.parse("the CLI exits with code {expected:d}"))
def then_cli_exit_code(cli_run: dict[str, typ.Any], expected: int) -> None:
    """Assert that the CLI terminated with ``expected`` exit code."""
    assert cli_run["returncode"] == expected, (
        f"the CLI must exit with code {expected}, "
        f"but exited with {cli_run['returncode']}"
    )


@then(parsers.parse('the stderr contains "{expected}"'))
def then_stderr_contains(cli_run: dict[str, typ.Any], expected: str) -> None:
    """Assert that ``expected`` appears in the captured stderr output."""
    assert expected in cli_run["stderr"], (
        f"stderr must mention {expected!r}, but captured:\n{cli_run['stderr']}"
    )


@then(parsers.parse('the stdout does not contain "{unexpected}"'))
def then_stdout_does_not_contain(cli_run: CliRunResult, unexpected: str) -> None:
    """Assert that ``unexpected`` is absent from the captured stdout output."""
    assert unexpected not in cli_run["stdout"], (
        f"expected {unexpected!r} to be absent from stdout:\n{cli_run['stdout']}"
    )


@then(parsers.parse('the stderr contains workspace path "{relative}"'))
def then_stderr_contains_workspace_path(
    cli_run: dict[str, typ.Any], relative: str
) -> None:
    """Assert stderr contains the absolute path ``relative`` under the workspace.

    The workspace root is a per-test temporary directory, so scenarios cannot
    hard-code its absolute path. Resolving ``relative`` against
    ``cli_run["workspace"]`` lets a scenario assert a specific lockfile or
    manifest path — distinguishing, for example, the workspace-root
    ``Cargo.lock`` from a nested crate's — rather than a substring both share.
    """
    expected = str(cli_run["workspace"] / relative)
    assert expected in cli_run["stderr"], (
        f"expected workspace path {expected!r} in stderr:\n{cli_run['stderr']}"
    )


@then(parsers.parse('the workspace manifest version is "{version}"'))
def then_workspace_manifest_version(
    cli_run: dict[str, typ.Any],
    version: str,
) -> None:
    """Validate the workspace manifest was updated to ``version``."""
    manifest_path = cli_run["workspace"] / "Cargo.toml"
    document = toml_utils.load_manifest(manifest_path)
    workspace_package = document["workspace"]["package"]
    assert workspace_package["version"] == version, (
        f"the workspace package version must be {version!r} after the bump, "
        f"but is {workspace_package['version']!r}"
    )


@then(parsers.parse('the crate "{crate_name}" manifest version is "{version}"'))
def then_crate_manifest_version(
    cli_run: dict[str, typ.Any],
    crate_name: str,
    version: str,
) -> None:
    """Validate the crate manifest was updated to ``version``."""
    manifest_path = cli_run["workspace"] / "crates" / crate_name / "Cargo.toml"
    document = toml_utils.load_manifest(manifest_path)
    assert document["package"]["version"] == version, (
        f"crate {crate_name!r} must record version {version!r} after the bump, "
        f"but records {document['package']['version']!r}"
    )


def _extract_dependency_requirement(entry: object) -> str:
    """Return the version requirement string recorded in a dependency entry."""
    # ``tomlkit.Item`` is the base class of every parsed value, so it cannot
    # head a ``match``: it would swallow the string and table arms below and
    # the inline-table entry ``{version = "~1.2.3", path = "../alpha"}`` would
    # never unwrap. Order the concrete types first and unwrap the item only
    # once no more specific arm has matched.
    match entry:
        case InlineTable() | Table():
            version_value = entry.get("version")
            return _extract_dependency_requirement(version_value)
        case Item():
            value = entry.value
            if isinstance(value, str):
                return value
        case str():
            return entry
    message = f"Dependency version entry is not a string: {entry!r}"
    raise AssertionError(message)


@dc.dataclass(frozen=True, slots=True)
class DependencyCheck:
    """Specification for checking a dependency requirement."""

    crate_name: str
    dependency_name: str
    section: str
    expected_requirement: str


def then_dependency_requirement(
    cli_run: dict[str, typ.Any],
    check: DependencyCheck,
) -> None:
    """Assert that an internal dependency requirement reflects the new version.

    Parameters
    ----------
    cli_run : dict[str, typ.Any]
        The captured CLI run details from a preceding step.
    check : DependencyCheck
        The dependency requirement specification to verify.

    Raises
    ------
    AssertionError
        If the section, dependency, or requirement does not match.
    """
    crate_name = check.crate_name
    dependency_name = check.dependency_name
    section = check.section
    expected = check.expected_requirement
    manifest_path = cli_run["workspace"] / "crates" / crate_name / "Cargo.toml"
    document = toml_utils.load_manifest(manifest_path)
    try:
        dependency_table = document[section]
    except KeyError as exc:  # pragma: no cover - defensive guard
        message = f"Section {section!r} missing from manifest {manifest_path}"
        raise AssertionError(message) from exc
    entry = dependency_table.get(dependency_name)
    if entry is None:
        message = (
            "Dependency "
            f"{dependency_name!r} missing from section {section!r} in {manifest_path}"
        )
        raise AssertionError(message)
    requirement = _extract_dependency_requirement(entry)
    assert requirement == expected, (
        f"the {dependency_name!r} dependency in {section!r} of {crate_name!r} "
        f"must require {expected!r}, but requires {requirement!r}"
    )


@then(parsers.parse('the dependency "{dependency_spec}" has requirement "{expected}"'))
def _then_dependency_requirement_step(
    cli_run: dict[str, typ.Any],
    dependency_spec: str,
    expected: str,
) -> None:
    """Assert an internal dependency requirement from a ``crate:dep@section`` spec."""
    parts = dependency_spec.split(":", maxsplit=1)
    if len(parts) != 2:
        message = (
            "Dependency specification must contain exactly one ':' separator: "
            f"{dependency_spec!r}"
        )
        raise AssertionError(message)
    crate_name, dep_segment = parts
    dep_and_section = dep_segment.split("@", maxsplit=1)
    if len(dep_and_section) != 2:
        message = (
            "Dependency specification must contain exactly one '@' separator: "
            f"{dependency_spec!r}"
        )
        raise AssertionError(message)
    dependency_name, section = dep_and_section
    then_dependency_requirement(
        cli_run,
        DependencyCheck(
            crate_name=crate_name,
            dependency_name=dependency_name,
            section=section,
            expected_requirement=expected,
        ),
    )


# Keep step-registration imports at the module end so pytest-bdd loads them
# after these shared steps are defined; their deliberate placement requires
# ``isort: skip``.
from . import test_bump_steps as _bump_steps  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_given_steps as _publish_given  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_when_steps as _publish_when  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_credentials_then_steps as _publish_credentials  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_diagnostics_then_steps as _publish_diagnostics  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_invocation_order_then_steps as _publish_invocation_order  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_plan_then_steps as _publish_plan  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_preflight_then_steps as _publish_preflight  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_sccache_then_steps as _publish_sccache  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
from . import test_publish_staged_manifest_then_steps as _publish_staged  # ruff: ignore[module-import-not-at-top-of-file, unused-import]  # isort: skip
