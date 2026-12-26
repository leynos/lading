"""Cargo metadata fixtures used by behavioural CLI tests."""

import collections.abc as cabc
import json
import textwrap
import typing as typ
from pathlib import Path

import pytest
from cmd_mox import CmdMox
from pytest_bdd import given

from tests.bdd.steps.test_data_helpers import (
    _build_package_metadata,
    _create_test_crate,
)
from tests.helpers.workspace_helpers import install_cargo_stub, stub_cargo_metadata


def _write_workspace_manifest(
    workspace_directory: Path,
    members: cabc.Sequence[str],
    version: str = "0.1.0",
) -> None:
    """Write a minimal workspace manifest for behavioural test fixtures.

    Parameters
    ----------
    workspace_directory:
        Root directory that will contain the ``Cargo.toml`` workspace manifest.
    members:
        Relative paths of the workspace members to include in the manifest.
    version:
        Workspace package version to record in the manifest. Defaults to
        ``"0.1.0"`` to align with the common test fixtures.

    """
    workspace_manifest = workspace_directory / "Cargo.toml"
    members_literal = ", ".join(f'"{member}"' for member in members)
    manifest_text = textwrap.dedent(
        f"""
        [workspace]
        members = [{members_literal}]

        [workspace.package]
        version = "{version}"
        """
    ).lstrip()
    workspace_manifest.write_text(manifest_text, encoding="utf-8")


def _write_workspace_readme(
    workspace_directory: Path, content: str = "# Workspace README\n"
) -> Path:
    """Create or overwrite a workspace README for behavioural fixtures."""
    readme_path = workspace_directory / "README.md"
    readme_path.write_text(content, encoding="utf-8")
    return readme_path


def _write_adopted_readme(crate_dir: Path) -> None:
    """Write the README an earlier ``lading bump`` left in an adopting crate.

    ``lading publish`` refuses an adopting crate without one. The content is
    deliberately out of date, so ``lading bump`` still has a copy to rewrite.
    """
    (crate_dir / "README.md").write_text("# Earlier adopted README\n", encoding="utf-8")


def _mock_cargo_metadata(
    cmd_mox: CmdMox,
    workspace_directory: Path,
    packages: cabc.Sequence[dict[str, typ.Any]],
    *,
    tracked_lockfiles: str = "",
) -> None:
    """Register a ``cargo metadata`` stub response for behavioural tests.

    Every package in ``packages`` is a workspace member: the member identifiers
    are derived from each package's name using the ``<name>-id`` convention the
    fixtures share, so a caller cannot name a member that has no package.

    Parameters
    ----------
    cmd_mox:
        CmdMox instance used to mock command executions within the tests.
    workspace_directory:
        Root directory of the temporary workspace that ``cargo`` should
        consider when producing metadata.
    packages:
        Sequence of package dictionaries to include in the mocked metadata
        payload; each is also listed in ``workspace_members``.
    tracked_lockfiles:
        Newline-terminated ``git ls-files`` output naming the tracked
        ``Cargo.lock`` files. Empty means no tracked lockfiles.

    """
    payload = {
        "workspace_root": str(workspace_directory),
        "packages": list(packages),
        "workspace_members": [f"{package['name']}-id" for package in packages],
    }
    stub_cargo_metadata(cmd_mox, json.dumps(payload))
    cmd_mox.stub("git").with_args("ls-files", "**/Cargo.lock", "Cargo.lock").returns(
        exit_code=0, stdout=tracked_lockfiles, stderr=""
    ).any_order()
    cmd_mox.stub("cargo::update").with_args(
        "--workspace",
        "--manifest-path",
        str(workspace_directory / "Cargo.toml"),
    ).returns(exit_code=0, stdout="", stderr="").any_order()


@given("cargo metadata describes a sample workspace")
def given_cargo_metadata_sample(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub ``cargo metadata`` for CLI behavioural tests."""
    install_cargo_stub(cmd_mox, monkeypatch)
    crate_dir = workspace_directory / "crates" / "alpha"
    crate_dir.mkdir(parents=True)
    manifest_path = crate_dir / "Cargo.toml"
    manifest_path.write_text(
        """
        [package]
        name = "alpha"
        version = "0.1.0"
        readme.workspace = true
        """,
        encoding="utf-8",
    )
    _write_workspace_readme(workspace_directory)
    _write_adopted_readme(crate_dir)
    _write_workspace_manifest(workspace_directory, ["crates/alpha"])
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=[
            _build_package_metadata(
                "alpha",
                manifest_path,
                version="0.1.0",
            )
        ],
    )


@given("cargo metadata describes a sample workspace with a tracked member lockfile")
def given_cargo_metadata_with_member_lockfile(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub Cargo and Git for a workspace member with its own tracked lockfile.

    The member is a real workspace package, so ``_payload_for_manifest``
    reports the outer workspace root for its manifest. Its adjacent
    ``Cargo.lock`` is therefore discovered but never regenerated, which is the
    case the bump summary must name.

    Parameters
    ----------
    cmd_mox : CmdMox
        Command-double fixture used to stub Git, Cargo, and metadata commands.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to install the Cargo command shim for the scenario.
    workspace_directory : Path
        Temporary workspace containing the member and its tracked lockfile.
    """
    install_cargo_stub(cmd_mox, monkeypatch)
    crate_dir = workspace_directory / "crates" / "alpha"
    crate_dir.mkdir(parents=True)
    manifest_path = crate_dir / "Cargo.toml"
    manifest_path.write_text(
        '[package]\nname = "alpha"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    (crate_dir / "Cargo.lock").write_text("version = 3\n", encoding="utf-8")
    _write_workspace_manifest(workspace_directory, ["crates/alpha"])
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=[_build_package_metadata("alpha", manifest_path, version="0.1.0")],
        tracked_lockfiles="Cargo.lock\ncrates/alpha/Cargo.lock\n",
    )


@given("the workspace README is removed")
def given_workspace_readme_removed(workspace_directory: Path) -> None:
    """Delete the workspace README to exercise error handling paths."""
    readme_path = workspace_directory / "README.md"
    if readme_path.exists():
        readme_path.unlink()


@given("cargo metadata describes a workspace with a dev dependency cycle")
def given_cargo_metadata_with_dev_dependency_cycle(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata where dev dependencies would falsely create a cycle."""
    install_cargo_stub(cmd_mox, monkeypatch)

    alpha_manifest = _create_test_crate(
        workspace_directory,
        "alpha",
        "0.1.0",
        dependencies_toml="""
            [dev-dependencies]
            beta = { version = "0.1.0", path = "../beta" }
        """,
    )
    beta_manifest = _create_test_crate(
        workspace_directory,
        "beta",
        "0.1.0",
        dependencies_toml="""
            [dependencies]
            alpha = { version = "0.1.0", path = "../alpha" }
        """,
    )
    _write_workspace_manifest(
        workspace_directory,
        ["crates/alpha", "crates/beta"],
    )

    packages = [
        _build_package_metadata(
            "alpha",
            alpha_manifest,
            dependencies=[
                {
                    "name": "beta",
                    "package": "beta-id",
                    "kind": "dev",
                }
            ],
        ),
        _build_package_metadata(
            "beta",
            beta_manifest,
            dependencies=[
                {
                    "name": "alpha",
                    "package": "alpha-id",
                }
            ],
        ),
    ]

    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=packages,
    )


@given("cargo metadata describes a workspace with a publish dependency cycle")
def given_cargo_metadata_with_dependency_cycle(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata for crates that form a dependency cycle."""
    install_cargo_stub(cmd_mox, monkeypatch)

    alpha_manifest = _create_test_crate(
        workspace_directory,
        "alpha",
        "0.1.0",
        dependencies_toml="""
            [dependencies]
            beta = { version = "0.1.0", path = "../beta" }
        """,
    )
    beta_manifest = _create_test_crate(
        workspace_directory,
        "beta",
        "0.1.0",
        dependencies_toml="""
            [dependencies]
            alpha = { version = "0.1.0", path = "../alpha" }
        """,
    )
    _write_workspace_manifest(
        workspace_directory,
        ["crates/alpha", "crates/beta"],
    )

    packages = [
        _build_package_metadata(
            "alpha",
            alpha_manifest,
            dependencies=[{"name": "beta", "package": "beta-id"}],
        ),
        _build_package_metadata(
            "beta",
            beta_manifest,
            dependencies=[{"name": "alpha", "package": "alpha-id"}],
        ),
    ]

    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=packages,
    )


@given(
    "cargo metadata describes a workspace with crates alpha and beta",
)
def given_cargo_metadata_two_crates(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata for a workspace containing two crates."""
    install_cargo_stub(cmd_mox, monkeypatch)
    crate_names = ("alpha", "beta")
    crate_entries = []
    members: list[str] = []
    for name in crate_names:
        crate_dir = workspace_directory / "crates" / name
        crate_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = crate_dir / "Cargo.toml"
        manifest_path.write_text(
            textwrap.dedent(
                f"""
                [package]
                name = "{name}"
                version = "0.1.0"
                readme.workspace = true
                """
            ).lstrip(),
            encoding="utf-8",
        )
        _write_adopted_readme(crate_dir)
        crate_entries.append(
            _build_package_metadata(
                name,
                manifest_path,
                version="0.1.0",
            )
        )
        members.append(f"crates/{name}")
    _write_workspace_readme(workspace_directory)
    _write_workspace_manifest(workspace_directory, members)
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=crate_entries,
    )


@given("cargo metadata describes a workspace with internal dependency requirements")
def given_cargo_metadata_with_internal_dependencies(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata for a workspace where beta depends on alpha across sections."""
    install_cargo_stub(cmd_mox, monkeypatch)
    alpha_manifest = _create_test_crate(workspace_directory, "alpha", "0.1.0")
    beta_dependencies = """
        [dependencies]
        alpha = "^0.1.0"

        [dev-dependencies]
        alpha = { version = "~0.1.0", path = "../alpha" }

        [build-dependencies.alpha]
        version = "0.1.0"
        path = "../alpha"
    """
    beta_manifest = _create_test_crate(
        workspace_directory, "beta", "0.1.0", dependencies_toml=beta_dependencies
    )
    _write_workspace_manifest(
        workspace_directory,
        ["crates/alpha", "crates/beta"],
    )

    beta_dependency_entries = [
        {"name": "alpha", "package": "alpha-id"},
        {"name": "alpha", "package": "alpha-id", "kind": "dev"},
        {"name": "alpha", "package": "alpha-id", "kind": "build"},
    ]
    packages = [
        _build_package_metadata("alpha", alpha_manifest),
        _build_package_metadata(
            "beta", beta_manifest, dependencies=beta_dependency_entries
        ),
    ]
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=packages,
    )
