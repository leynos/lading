"""Integration tests for manifest version updates in :mod:`lading.commands.bump`."""

import dataclasses as dc
import pathlib
import typing as typ

import pytest
from tomlkit import items as tk_items
from tomlkit import parse as parse_toml

from lading import config as config_module
from lading.commands import bump, bump_manifests
from lading.workspace import WorkspaceDependency, WorkspaceGraph
from tests.helpers.cwd import chdir_for_test
from tests.helpers.workspace_builders import (
    _build_workspace_with_internal_deps,
    _CrateSpec,
    _create_alpha_crate,
    _create_beta_crate_with_dependencies,
    _load_version,
    _make_config,
    _make_workspace,
    _write_workspace_manifest,
)

if typ.TYPE_CHECKING:
    from _pytest.monkeypatch import MonkeyPatch
    from syrupy.assertion import SnapshotAssertion


@dc.dataclass(frozen=True, slots=True)
class _NoChangeScenario:
    """Parameters describing expected output when no manifests change."""

    test_id: str
    dry_run: bool
    expected_message: str


def _extract_alpha_dependency_entries(
    manifest_path: pathlib.Path,
) -> tuple[tk_items.String, tk_items.InlineTable, tk_items.Table]:
    """Return the alpha dependency entries across manifest sections.

    The three sections spell the same dependency three different ways: a bare
    version string, an inline table, and a dotted sub-table. Each declared
    return type names the item ``tomlkit`` actually parses for that spelling,
    which is what makes the subscripts in the assertions type-check.

    Returns
    -------
    tuple[tk_items.String, tk_items.InlineTable, tk_items.Table]
        The ``[dependencies]`` requirement, the ``[dev-dependencies]`` inline
        table, and the ``[build-dependencies]`` sub-table, in that order.
    """
    document = parse_toml(manifest_path.read_text(encoding="utf-8"))
    dependency = document["dependencies"]["alpha"]
    dev_entry = document["dev-dependencies"]["alpha"]
    build_entry = document["build-dependencies"]["alpha"]
    assert isinstance(dependency, tk_items.String), (
        "[dependencies] alpha must be a version string"
    )
    assert isinstance(dev_entry, tk_items.InlineTable), (
        "[dev-dependencies] alpha must be an inline table"
    )
    assert isinstance(build_entry, tk_items.Table), (
        "[build-dependencies] alpha must be a sub-table"
    )
    return dependency, dev_entry, build_entry


def test_run_updates_workspace_and_members(
    tmp_path: pathlib.Path, snapshot: SnapshotAssertion
) -> None:
    """`bump.run` updates the workspace and member manifest versions."""
    workspace = _make_workspace(tmp_path)
    configuration = _make_config()
    options = bump.BumpOptions(configuration=configuration, workspace=workspace)
    message = bump.run(tmp_path, "1.2.3", options=options)
    assert message == snapshot, (
        "the bump report must match the recorded summary for this workspace"
    )
    assert (
        _load_version(tmp_path / "Cargo.toml", ("workspace", "package")) == "1.2.3"
    ), "root workspace.package version not updated"
    for crate in workspace.crates:
        assert _load_version(crate.manifest_path, ("package",)) == "1.2.3", (
            f"crate manifest version not updated: {crate.manifest_path}"
        )


def test_run_updates_root_package_section(tmp_path: pathlib.Path) -> None:
    """The workspace manifest `[package]` section also receives the new version."""
    workspace = _make_workspace(tmp_path)
    manifest_path = tmp_path / "Cargo.toml"
    manifest_path.write_text(
        "[package]\n"
        'name = "workspace"\n'
        'version = "0.1.0"\n\n'
        "[workspace]\n"
        'members = ["crates/alpha", "crates/beta"]\n\n'
        "[workspace.package]\n"
        'version = "0.1.0"\n'
    )
    configuration = _make_config()
    bump.run(
        tmp_path,
        "7.8.9",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )
    assert _load_version(manifest_path, ("package",)) == "7.8.9", (
        "root [package] version not updated"
    )
    assert _load_version(manifest_path, ("workspace", "package")) == "7.8.9", (
        "root [workspace.package] version not updated"
    )


def test_run_skips_excluded_crates(tmp_path: pathlib.Path) -> None:
    """Crates listed in `bump.exclude` retain their original version."""
    workspace = _make_workspace(tmp_path)
    excluded = workspace.crates[0]
    configuration = _make_config(exclude=(excluded.name,))
    bump.run(
        tmp_path,
        "2.0.0",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )
    assert (
        _load_version(tmp_path / "Cargo.toml", ("workspace", "package")) == "2.0.0"
    ), "workspace version should still bump when a crate is excluded"
    assert _load_version(excluded.manifest_path, ("package",)) == "0.1.0", (
        f"excluded crate version should be unchanged: {excluded.manifest_path}"
    )
    included = workspace.crates[1]
    assert _load_version(included.manifest_path, ("package",)) == "2.0.0", (
        f"included crate version not updated: {included.manifest_path}"
    )


def test_run_updates_internal_dependency_versions(tmp_path: pathlib.Path) -> None:
    """Internal dependency requirements are updated across dependency sections."""
    alpha_package_id = "alpha-id"
    alpha_crate = _create_alpha_crate(tmp_path)
    beta_crate = _create_beta_crate_with_dependencies(tmp_path, alpha_package_id)
    _write_workspace_manifest(
        tmp_path,
        (
            "crates/alpha",
            "crates/beta",
        ),
    )
    workspace = WorkspaceGraph(
        workspace_root=tmp_path, crates=(alpha_crate, beta_crate)
    )

    configuration = _make_config()
    bump.run(
        tmp_path,
        "1.2.3",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )

    dependency_version, dev_entry, build_entry = _extract_alpha_dependency_entries(
        beta_crate.manifest_path
    )
    assert dependency_version.value == "^1.2.3", "[dependencies] version requirement"
    assert dev_entry["version"].value == "~1.2.3", "[dev-dependencies] version"
    assert dev_entry["path"].value == "../alpha", "[dev-dependencies] path"
    assert build_entry["version"].value == "1.2.3", "[build-dependencies] version"
    assert build_entry["path"].value == "../alpha", "[build-dependencies] path"


def test_run_updates_renamed_internal_dependency_versions(
    tmp_path: pathlib.Path,
) -> None:
    """Aliased workspace dependencies are updated using their manifest name."""
    workspace, manifests = _build_workspace_with_internal_deps(
        tmp_path,
        specs=(
            _CrateSpec(name="alpha"),
            _CrateSpec(
                name="beta",
                manifest_extra="""
                [dependencies]
                alpha-core = { package = "alpha", version = "^0.1.0" }
                """,
                dependencies=(
                    WorkspaceDependency(
                        package_id="alpha-id",
                        name="alpha",
                        manifest_name="alpha-core",
                        kind=None,
                    ),
                ),
            ),
        ),
    )

    configuration = _make_config()
    bump.run(
        tmp_path,
        "2.3.4",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )

    beta_manifest = manifests["beta"]
    beta_document = parse_toml(beta_manifest.read_text(encoding="utf-8"))
    dependency_entry = beta_document["dependencies"]["alpha-core"]
    assert dependency_entry["version"].value == "^2.3.4", (
        "aliased dependency 'alpha-core' version not updated"
    )
    assert dependency_entry["package"].value == "alpha", (
        "aliased dependency should retain its 'package' rename"
    )


def test_render_manifest_updates_only_selected_dotted_dependency(
    tmp_path: pathlib.Path,
) -> None:
    """Dotted manifest entries follow exact-key selection, not the package field.

    The fixture separates the two rules in both directions. ``alpha-core`` is
    selected only by its key because its ``package`` names an unrelated
    package, while ``alpha`` is selected only by a ``package`` rule because its
    key is not a target. A package-based selector would invert both outcomes.
    """
    manifest_path = tmp_path / "Cargo.toml"
    manifest_path.write_text(
        '[package]\nname = "demo"\nversion = "0.1.0"\n\n'
        "[dependencies]\n"
        'alpha-core.package = "unrelated"\n'
        'alpha-core.version = "1.0.0"\n'
        'alpha.package = "alpha-core"\n'
        'alpha.version = "1.0.0"\n',
        encoding="utf-8",
    )

    rendered = bump_manifests.render_manifest(
        manifest_path,
        (),
        "2.0.0",
        bump_manifests.ManifestRenderOptions(
            dependency_sections={"dependencies": {"alpha-core"}}
        ),
    )

    assert rendered is not None, "the selected dotted dependency must be rewritten"
    assert 'alpha-core.version = "2.0.0"' in rendered, (
        "the exactly named dotted dependency must reach the target version"
    )
    assert 'alpha.version = "1.0.0"' in rendered, (
        "a key whose package names the target must stay untouched"
    )


def test_run_normalizes_workspace_root(
    tmp_path: pathlib.Path, monkeypatch: MonkeyPatch
) -> None:
    """The command resolves the workspace root before applying updates."""
    workspace_root = tmp_path / "workspace-root"
    workspace = _make_workspace(workspace_root)
    configuration = _make_config()
    relative = pathlib.Path("workspace-root")
    chdir_for_test(monkeypatch, tmp_path)
    bump.run(
        relative,
        "3.4.5",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )
    manifest_path = workspace_root / "Cargo.toml"
    assert _load_version(manifest_path, ("workspace", "package")) == "3.4.5", (
        "workspace version not updated after root normalization"
    )


def test_run_uses_loaded_configuration_and_workspace(
    tmp_path: pathlib.Path, monkeypatch: MonkeyPatch
) -> None:
    """`bump.run` loads the configuration and workspace when omitted."""
    workspace = _make_workspace(tmp_path)
    configuration = _make_config()
    monkeypatch.setattr(config_module, "current_configuration", lambda: configuration)
    monkeypatch.setattr(
        "lading.workspace.load_bump_workspace",
        lambda root, **_kwargs: workspace,
    )
    bump.run(tmp_path, "9.9.9")
    assert (
        _load_version(tmp_path / "Cargo.toml", ("workspace", "package")) == "9.9.9"
    ), "workspace version not updated when config and workspace are auto-loaded"


@pytest.mark.parametrize(
    "scenario",
    [
        _NoChangeScenario(
            test_id="live",
            dry_run=False,
            expected_message=(
                "No manifest changes required; all versions already 0.1.0. "
                "Documentation pass checked 0 file(s); lockfile regeneration "
                "skipped because no manifest changed."
            ),
        ),
        _NoChangeScenario(
            test_id="dry-run",
            dry_run=True,
            expected_message=(
                "Dry run; no manifest changes required; all versions already "
                "0.1.0. Documentation pass checked 0 file(s); lockfile "
                "regeneration skipped because no manifest changed."
            ),
        ),
    ],
    ids=lambda scenario: scenario.test_id,
)
def test_run_reports_when_versions_already_match(
    tmp_path: pathlib.Path,
    scenario: _NoChangeScenario,
    monkeypatch: MonkeyPatch,
    snapshot: SnapshotAssertion,
) -> None:
    """Report the no-op message for both live and dry-run invocations."""
    workspace = _make_workspace(tmp_path)
    configuration = _make_config()

    def fail_regeneration(*args: object, **kwargs: object) -> typ.NoReturn:
        """Fail the test if a no-op bump attempts lockfile regeneration."""
        pytest.fail("no-op bumps must not regenerate lockfiles")

    monkeypatch.setattr(
        bump.bump_lockfiles,
        "regenerate_lockfiles",
        fail_regeneration,
    )
    message = bump.run(
        tmp_path,
        "0.1.0",
        options=bump.BumpOptions(
            dry_run=scenario.dry_run,
            configuration=configuration,
            workspace=workspace,
        ),
    )
    assert message == scenario.expected_message, (
        "the no-op message must disclose the documentation and lockfile stages"
    )
    assert message == snapshot, (
        "both live and dry-run no-op bumps must report the canonical message"
    )


def test_run_dry_run_reports_changes_without_modifying_files(
    tmp_path: pathlib.Path, snapshot: SnapshotAssertion
) -> None:
    """Dry-running the command reports planned changes without touching manifests."""
    workspace = _make_workspace(tmp_path)
    configuration = _make_config()
    manifest_paths = [
        tmp_path / "Cargo.toml",
        *[crate.manifest_path for crate in workspace.crates],
    ]
    original_contents = {
        path: path.read_text(encoding="utf-8") for path in manifest_paths
    }

    message = bump.run(
        tmp_path,
        "1.2.3",
        options=bump.BumpOptions(
            dry_run=True,
            rebuild_lockfiles=False,
            configuration=configuration,
            workspace=workspace,
        ),
    )

    assert message == snapshot, (
        "a dry run must report the same planned changes as a live bump"
    )
    for path in manifest_paths:
        assert path.read_text(encoding="utf-8") == original_contents[path], (
            f"dry run must not modify manifest: {path}"
        )


@pytest.mark.parametrize(
    ("section", "versions"),
    [
        ("dependencies", ('"0.1.0"', "1.2.3", "1.2.3")),
        ("dev-dependencies", ('"~0.1.0"', "2.0.0", "~2.0.0")),
        ("build-dependencies", ('{ version = "0.1.0" }', "3.0.0", "3.0.0")),
    ],
    ids=["dependencies", "dev-dependencies", "build-dependencies"],
)
def test_run_updates_workspace_dependency_sections(
    tmp_path: pathlib.Path,
    section: str,
    versions: tuple[str, str, str],
) -> None:
    """Workspace dependency entries in [workspace.<section>] are updated."""
    version_spec, target_version, expected_version = versions
    workspace = _make_workspace(tmp_path)
    manifest_path = tmp_path / "Cargo.toml"
    manifest_path.write_text(
        "[workspace]\n"
        'members = ["crates/alpha", "crates/beta"]\n\n'
        "[workspace.package]\n"
        'version = "0.1.0"\n\n'
        f"[workspace.{section}]\n"
        f"alpha = {version_spec}\n",
        encoding="utf-8",
    )
    configuration = _make_config()
    bump.run(
        tmp_path,
        target_version,
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )

    document = parse_toml(manifest_path.read_text(encoding="utf-8"))
    entry = document["workspace"][section]["alpha"]
    # Handle both string format ("0.1.0") and table format ({ version = "0.1.0" })
    if isinstance(entry, (tk_items.Table, tk_items.InlineTable)):
        actual_version = entry["version"].value
    else:
        actual_version = entry.value
    assert actual_version == expected_version, (
        f"[workspace.{section}] alpha version not updated as expected"
    )


def test_run_updates_workspace_dependency_prefixes(tmp_path: pathlib.Path) -> None:
    """Workspace dependency requirements preserve prefixes and extra fields."""
    workspace = _make_workspace(tmp_path)
    manifest_path = tmp_path / "Cargo.toml"
    manifest_path.write_text(
        "[workspace]\n"
        'members = ["crates/alpha", "crates/beta"]\n\n'
        "[workspace.package]\n"
        'version = "0.1.0"\n\n'
        "[workspace.dependencies]\n"
        'alpha = "^0.1.0"\n'
        'beta = { version = "~0.1.0", path = "crates/beta" }\n',
        encoding="utf-8",
    )
    configuration = _make_config()
    bump.run(
        tmp_path,
        "1.2.3",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )

    document = parse_toml(manifest_path.read_text(encoding="utf-8"))
    assert document["workspace"]["dependencies"]["alpha"].value == "^1.2.3", (
        "alpha caret requirement not updated"
    )
    beta_entry = document["workspace"]["dependencies"]["beta"]
    assert beta_entry["version"].value == "~1.2.3", "beta tilde requirement not updated"
    assert beta_entry["path"].value == "crates/beta", (
        "beta path field should be preserved"
    )
