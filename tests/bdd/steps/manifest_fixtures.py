"""Manifest-related behavioural fixtures for CLI scenarios."""

import typing as typ
from pathlib import Path

from pytest_bdd import given, parsers, then
from tomlkit import inline_table, table

from lading.testing import toml_utils

if typ.TYPE_CHECKING:
    import pytest
    from cmd_mox import CmdMox


def _update_manifest_version(
    manifest_path: Path,
    version: str,
    keys: tuple[str, ...],
) -> None:
    """Update the version at the nested ``keys`` path in ``manifest_path``."""
    document = toml_utils.load_manifest(manifest_path)
    target = document
    for key in keys[:-1]:
        try:
            target = target[key]
        except KeyError as exc:  # pragma: no cover - defensive guard
            path = "/".join(keys)
            message = f"Key path {path!r} missing from manifest {manifest_path}"
            raise AssertionError(message) from exc
    target[keys[-1]] = version
    manifest_path.write_text(document.as_string(), encoding="utf-8")


def _update_crate_manifests(crates_root: Path, version: str) -> None:
    """Update the version in all crate manifests under ``crates_root``."""
    if not crates_root.exists():
        message = f"Crates directory not found: {crates_root}"
        raise AssertionError(message)
    for child in crates_root.iterdir():
        if not child.is_dir():
            continue
        manifest_path = child / "Cargo.toml"
        _update_manifest_version(
            manifest_path,
            version,
            ("package", "version"),
        )


def _prepare_published_gpui_e2e_fixture(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    workspace_directory: Path,
) -> bytes:
    """Build the prerelease workspace and return the fixture's original bytes."""
    from tests.helpers.workspace_helpers import install_cargo_stub

    from .metadata_fixtures import _mock_cargo_metadata, _write_workspace_manifest
    from .test_data_helpers import _build_package_metadata, _create_test_crate

    version = "0.6.0-beta4"
    crate_names = (
        "rstest-bdd",
        "rstest-bdd-harness",
        "rstest-bdd-harness-gpui",
        "rstest-bdd-macros",
    )
    patch_crate_names = (*crate_names, "rstest-bdd-patterns", "rstest-bdd-policy")
    install_cargo_stub(cmd_mox, monkeypatch)
    manifests = [
        _create_test_crate(workspace_directory, name, version)
        for name in patch_crate_names
    ]
    _write_workspace_manifest(
        workspace_directory,
        [f"crates/{name}" for name in patch_crate_names],
        version=version,
    )
    _mock_cargo_metadata(
        cmd_mox,
        workspace_directory,
        packages=[
            _build_package_metadata(name, manifest, version=version)
            for name, manifest in zip(patch_crate_names, manifests, strict=True)
        ],
    )
    fixture = workspace_directory / "tests/fixtures/published-gpui-e2e/Cargo.toml"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture_lines = [
        "[dependencies]",
        *(f'{name} = "{version}"' for name in crate_names),
        "",
        "[patch.crates-io]",
    ]
    for name in patch_crate_names:
        patch_path = f"../../../target/published-gpui-e2e/{name}-{version}"
        fixture_lines.append(f'{name} = {{ path = "{patch_path}" }}')
    fixture_lines.append("")
    fixture.write_text("\n".join(fixture_lines), encoding="utf-8")
    config_path = workspace_directory / "lading.toml"
    config_text = config_path.read_text(encoding="utf-8")
    config_text += (
        "\n[[bump.manifest_rewrites]]\n"
        'paths = ["tests/fixtures/published-gpui-e2e/Cargo.toml"]\n'
        "\n[[bump.manifest_rewrites.string_values]]\n"
        'table = ["patch", "crates-io"]\n'
        'field = "path"\n'
        'template = "{crate}-{version}"\n'
    )
    config_path.write_text(config_text, encoding="utf-8")
    return fixture.read_bytes()


@given(parsers.parse('the workspace manifests record version "{version}"'))
def given_workspace_versions_match(
    workspace_directory: Path,
    version: str,
) -> None:
    """Ensure the workspace and member manifests record ``version``."""
    workspace_manifest = workspace_directory / "Cargo.toml"
    _update_manifest_version(
        workspace_manifest,
        version,
        ("workspace", "package", "version"),
    )
    crates_root = workspace_directory / "crates"
    _update_crate_manifests(crates_root, version)


def _inheriting_manifest(crate_name: str) -> bytes:
    """Return the manifest of a crate that inherits the workspace version."""
    return f'[package]\nname = "{crate_name}"\nversion.workspace = true\n'.encode()


@given(
    parsers.parse('the crate "{crate_name}" inherits its version from the workspace')
)
def given_crate_inherits_version(workspace_directory: Path, crate_name: str) -> None:
    """Replace the crate manifest with one inheriting the workspace version."""
    manifest_path = workspace_directory / "crates" / crate_name / "Cargo.toml"
    manifest_path.write_bytes(_inheriting_manifest(crate_name))


@then(
    parsers.parse(
        'the crate "{crate_name}" manifest still inherits the workspace version'
    )
)
def then_crate_still_inherits_version(
    workspace_directory: Path, crate_name: str
) -> None:
    """Assert the inheriting manifest is byte-for-byte unchanged."""
    manifest_path = workspace_directory / "crates" / crate_name / "Cargo.toml"
    actual = manifest_path.read_bytes()
    assert actual == _inheriting_manifest(crate_name), (
        f"the inheriting manifest changed: {actual!r}"
    )


@given(parsers.parse('the workspace file "{relative_path}" contains "{contents}"'))
def given_workspace_file_contents(
    workspace_directory: Path, relative_path: str, contents: str
) -> None:
    """Create or overwrite ``relative_path`` with ``contents`` inside the workspace."""
    target = workspace_directory / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(contents, encoding="utf-8")


@given(parsers.parse('the workspace manifest patches crates "{crate_names}"'))
def given_workspace_manifest_patch_entries(
    workspace_directory: Path,
    crate_names: str,
) -> None:
    """Ensure ``[patch.crates-io]`` defines entries for ``crate_names``."""
    manifest_path = workspace_directory / "Cargo.toml"
    names = [name.strip() for name in crate_names.split(",") if name.strip()]
    document = toml_utils.load_manifest(manifest_path)
    patch_table = document.get("patch")
    if patch_table is None:
        patch_table = table()
        document["patch"] = patch_table
    crates_io = patch_table.get("crates-io")
    if crates_io is None:
        crates_io = table()
        patch_table["crates-io"] = crates_io
    for name in names:
        entry = inline_table()
        entry.update({"path": f"../{name}"})
        crates_io[name] = entry
    manifest_path.write_text(document.as_string(), encoding="utf-8")
