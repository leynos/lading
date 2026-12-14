"""Cargo metadata fixtures for publish filtering and ordering scenarios.

These fixtures build workspaces whose members are publishable or skipped, and
whose crates chain together by dependency. They were split out of
``metadata_fixtures`` so that module stays within the 400-line guideline; the
shared ``cargo metadata`` stub remains in ``metadata_fixtures``.
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path

import pytest
from cmd_mox import CmdMox
from pytest_bdd import given

from tests.bdd.steps.metadata_fixtures import (
    _mock_cargo_metadata,
    _write_workspace_manifest,
)
from tests.bdd.steps.test_data_helpers import (
    _build_package_metadata,
    _create_test_crate,
)
from tests.helpers.workspace_helpers import install_cargo_stub


def _install_publish_filter_metadata(
    workspace_directory: Path,
    crate_specs: cabc.Sequence[tuple[str, bool]],
    *,
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stub ``cargo metadata`` responses for publish filtering exercises."""
    install_cargo_stub(cmd_mox, monkeypatch)
    packages: list[dict[str, typ.Any]] = []
    member_entries: list[str] = []

    for name, publishable in crate_specs:
        crate_dir = workspace_directory / "crates" / name
        crate_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = crate_dir / "Cargo.toml"
        package_lines = [
            "[package]",
            f'name = "{name}"',
            'version = "0.1.0"',
        ]
        if not publishable:
            package_lines.append("publish = false")
        manifest_path.write_text("\n".join(package_lines) + "\n", encoding="utf-8")
        packages.append(
            _build_package_metadata(
                name,
                manifest_path,
                publish=None if publishable else False,
            )
        )
        member_entries.append(f"crates/{name}")

    _write_workspace_manifest(workspace_directory, member_entries)
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=packages,
    )


@given("cargo metadata describes a workspace with publish filtering cases")
def given_cargo_metadata_with_publish_filters(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata illustrating publishable, skipped, and missing crates.

    Parameters
    ----------
    cmd_mox : CmdMox
        Command-double fixture used to stub Git, Cargo, and metadata commands.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to install the Cargo command shim for the scenario.
    workspace_directory : Path
        Temporary workspace whose crates span the publish filtering cases.
    """
    _install_publish_filter_metadata(
        workspace_directory,
        (
            ("alpha", True),
            ("beta", False),
            ("gamma", True),
            ("delta", True),
        ),
        cmd_mox=cmd_mox,
        monkeypatch=monkeypatch,
    )


@given("cargo metadata describes a workspace with no publishable crates")
def given_cargo_metadata_without_publishable_crates(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata where manifest settings block every crate from publishing.

    Parameters
    ----------
    cmd_mox : CmdMox
        Command-double fixture used to stub Git, Cargo, and metadata commands.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to install the Cargo command shim for the scenario.
    workspace_directory : Path
        Temporary workspace whose crates are all unpublishable.
    """
    _install_publish_filter_metadata(
        workspace_directory,
        (
            ("alpha", False),
            ("beta", False),
        ),
        cmd_mox=cmd_mox,
        monkeypatch=monkeypatch,
    )


@given("cargo metadata describes a workspace with a publish dependency chain")
def given_cargo_metadata_with_dependency_chain(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> None:
    """Stub metadata for crates that depend on one another in sequence.

    Parameters
    ----------
    cmd_mox : CmdMox
        Command-double fixture used to stub Git, Cargo, and metadata commands.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to install the Cargo command shim for the scenario.
    workspace_directory : Path
        Temporary workspace whose crates form the dependency chain.
    """
    install_cargo_stub(cmd_mox, monkeypatch)

    alpha_manifest = _create_test_crate(workspace_directory, "alpha", "0.1.0")
    beta_manifest = _create_test_crate(
        workspace_directory,
        "beta",
        "0.1.0",
        dependencies_toml="""
            [dependencies]
            alpha = { version = "0.1.0", path = "../alpha" }
        """,
    )
    gamma_manifest = _create_test_crate(
        workspace_directory,
        "gamma",
        "0.1.0",
        dependencies_toml="""
            [dependencies]
            beta = { version = "0.1.0", path = "../beta" }
        """,
    )
    _write_workspace_manifest(
        workspace_directory,
        ["crates/alpha", "crates/beta", "crates/gamma"],
    )

    packages = [
        _build_package_metadata("alpha", alpha_manifest),
        _build_package_metadata(
            "beta",
            beta_manifest,
            dependencies=[{"name": "alpha", "package": "alpha-id"}],
        ),
        _build_package_metadata(
            "gamma",
            gamma_manifest,
            dependencies=[{"name": "beta", "package": "beta-id"}],
        ),
    ]

    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=packages,
    )
