"""Unit tests for bump runs that execute a validated write plan."""

from pathlib import Path

import pytest

from lading.commands import bump
from lading.utils.confinement import UnsafeBumpTargetError
from lading.workspace import WorkspaceCrate, WorkspaceGraph
from tests.helpers.workspace_builders import _make_config, _make_workspace


def test_root_member_manifest_is_written_once_with_merged_selectors(
    tmp_path: Path,
) -> None:
    """A root package that is also a member receives one combined write."""
    root_manifest = tmp_path / "Cargo.toml"
    root_manifest.write_text(
        '[package]\nname = "root"\nversion = "0.1.0"\n\n'
        '[workspace]\nmembers = ["root"]\n\n'
        '[workspace.package]\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    crate = WorkspaceCrate(
        name="root",
        version="0.1.0",
        manifest_path=root_manifest,
        root_path=tmp_path,
        publish=True,
        readme_is_workspace=False,
        dependencies=(),
    )
    options = bump.BumpOptions(
        rebuild_lockfiles=False,
        configuration=_make_config(),
        workspace=WorkspaceGraph(workspace_root=tmp_path, crates=(crate,)),
    )

    message = bump.run(tmp_path, "2.0.0", options=options)

    text = root_manifest.read_text(encoding="utf-8")
    assert text.count('version = "2.0.0"') == 2, (
        "the root package and workspace.package versions must both be updated once"
    )
    assert message == "Updated version to 2.0.0 in 1 manifest(s):\n- Cargo.toml", (
        "a root member must be reported as a single manifest change"
    )


def test_dry_run_and_live_report_the_same_changes(tmp_path: Path) -> None:
    """Dry and live runs compute the same change set."""
    dry_root = tmp_path / "dry"
    live_root = tmp_path / "live"
    messages: list[str] = []
    for root, is_dry in ((dry_root, True), (live_root, False)):
        root.mkdir()
        workspace = _make_workspace(root)
        messages.append(
            bump.run(
                root,
                "1.2.3",
                options=bump.BumpOptions(
                    dry_run=is_dry,
                    rebuild_lockfiles=False,
                    configuration=_make_config(),
                    workspace=workspace,
                ),
            )
        )

    dry_message, live_message = messages
    assert dry_message.startswith("Dry run; "), (
        "the dry run must identify itself in the summary"
    )
    assert (
        dry_message.removeprefix("Dry run; ").replace("would update", "Updated")
        == live_message
    ), "dry and live runs must report the same change set"
    dry_manifest = (dry_root / "Cargo.toml").read_text(encoding="utf-8")
    live_manifest = (live_root / "Cargo.toml").read_text(encoding="utf-8")
    assert "1.2.3" not in dry_manifest, "the dry run must not write the manifest"
    assert "1.2.3" in live_manifest, "the live run must write the manifest"


def test_rejected_plan_leaves_every_target_unchanged(tmp_path: Path) -> None:
    """A documentation glob escape aborts before any manifest write."""
    workspace_root = tmp_path / "workspace"
    outside = tmp_path / "outside"
    outside.mkdir()
    workspace = _make_workspace(workspace_root)
    sentinel = outside / "README.md"
    sentinel.write_text("external\n", encoding="utf-8")
    configuration = _make_config(documentation_globs=("../outside/README.md",))
    before = {
        crate.manifest_path: crate.manifest_path.read_text(encoding="utf-8")
        for crate in workspace.crates
    }
    before[workspace_root / "Cargo.toml"] = (workspace_root / "Cargo.toml").read_text(
        encoding="utf-8"
    )

    with pytest.raises(UnsafeBumpTargetError):
        bump.run(
            workspace_root,
            "1.2.3",
            options=bump.BumpOptions(
                rebuild_lockfiles=False,
                configuration=configuration,
                workspace=workspace,
            ),
        )

    for path, content in before.items():
        assert path.read_text(encoding="utf-8") == content, (
            f"preflight rejection must leave {path} unchanged"
        )
    assert sentinel.read_text(encoding="utf-8") == "external\n", (
        "the external sentinel must be untouched"
    )
