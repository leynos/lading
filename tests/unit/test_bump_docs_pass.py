"""Unit tests for the documentation pass record and the lockfile stage."""

import typing as typ
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import (
    bump,
    bump_docs,
    bump_pipeline,
    bump_plan,
    bump_plan_builder,
    bump_preview,
)
from lading.commands.bump_output import LockfileStage
from tests.helpers import workspace_builders
from tests.helpers.recording_lockfile_repository import RecordingLockfileRepository

if typ.TYPE_CHECKING:
    from lading.utils.confinement import ConfinedPath


def _read(path: ConfinedPath) -> str:
    """Return the file text the pass would read."""
    return path.path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "changed"),
    [
        pytest.param(
            '```toml\n[dependencies]\nalpha = "0.1.0"\n```\n', True, id="rewritable"
        ),
        pytest.param("# Alpha v0.1.0\n", False, id="prose-only"),
    ],
)
def test_the_pass_reports_every_selected_file(
    tmp_path: Path, text: str, *, changed: bool
) -> None:
    """The pass reports the count even when nothing changed."""
    (tmp_path / "README.md").write_text(text, encoding="utf-8")
    request = bump_docs.DocumentationUpdateRequest(
        target_version="1.2.3",
        updated_crates=frozenset({"alpha"}),
        read_source=_read,
        previous_versions=("0.1.0",),
    )

    result = bump_docs.prepare_documentation_pass(
        tmp_path,
        config_module.DocumentationConfig(globs=("README.md",)),
        request,
    )

    assert result.checked == 1, "the pass must count the file it read"
    (update,) = result.updates
    assert update.changed is changed, "the update must record whether it changed"


def test_the_pass_reports_references_for_unchanged_files(tmp_path: Path) -> None:
    """A prose-only file yields no write but does yield its survivors."""
    (tmp_path / "README.md").write_text(
        "# Alpha v0.1.0\n\nSee https://example.test/v0.1.0\n", encoding="utf-8"
    )
    request = bump_docs.DocumentationUpdateRequest(
        target_version="1.2.3",
        updated_crates=frozenset({"alpha"}),
        read_source=_read,
        previous_versions=("0.1.0",),
    )

    result = bump_docs.prepare_documentation_pass(
        tmp_path,
        config_module.DocumentationConfig(globs=("README.md",)),
        request,
    )

    assert result.updates[0].changed is False, "a prose-only file must not change"
    assert [(ref.path.name, ref.line) for ref in result.remaining] == [
        ("README.md", 1),
        ("README.md", 3),
    ], "both prose references must be reported"


def test_the_exported_updates_still_omit_unchanged_files(tmp_path: Path) -> None:
    """The public two-value rows keep their established semantics."""
    (tmp_path / "README.md").write_text("# Alpha v0.1.0\n", encoding="utf-8")
    request = bump_docs.DocumentationUpdateRequest(
        target_version="1.2.3",
        updated_crates=frozenset({"alpha"}),
        read_source=_read,
        previous_versions=("0.1.0",),
    )

    updates = bump_docs.prepare_documentation_updates(
        tmp_path,
        config_module.DocumentationConfig(globs=("README.md",)),
        request,
    )

    assert not updates, "an unchanged file must not appear in the export"


def test_prepare_plan_carries_the_checked_count_and_references(
    tmp_path: Path,
) -> None:
    """The plan carries the count and the survivors from preparation."""
    workspace = workspace_builders._make_workspace(tmp_path)
    (tmp_path / "README.md").write_text("# Alpha v0.1.0\n", encoding="utf-8")
    configuration = workspace_builders._make_config(documentation_globs=("README.md",))
    context = bump._initialize_bump_context(
        tmp_path,
        bump.BumpOptions(
            configuration=configuration,
            workspace=workspace,
            rebuild_lockfiles=False,
        ),
    )

    plan = bump_pipeline._prepare_plan(context, "1.2.3")

    assert plan.documentation_checked == 1, "the plan must carry the checked count"
    assert [ref.line for ref in plan.remaining_references] == [1], (
        "the plan must carry the surviving references"
    )


def test_excluded_crates_are_not_previous_versions(tmp_path: Path) -> None:
    """An excluded crate keeps its version, so it is not a previous version.

    The excluded crate's version is distinct from every updated crate's version
    and from the target, so the target subtraction cannot mask an excluded-crate
    leak. The README names that version, so a regression that seeds the advisory
    from excluded crates would report a hit here.
    """
    workspace, _manifests = workspace_builders._build_workspace_with_internal_deps(
        tmp_path,
        specs=(
            workspace_builders._CrateSpec(name="alpha", version="9.9.9"),
            workspace_builders._CrateSpec(name="beta", version="0.1.0"),
        ),
    )
    (tmp_path / "README.md").write_text("Pinned at 9.9.9.\n", encoding="utf-8")
    configuration = workspace_builders._make_config(
        exclude=("alpha",), documentation_globs=("README.md",)
    )
    context = bump._initialize_bump_context(
        tmp_path,
        bump.BumpOptions(
            configuration=configuration,
            workspace=workspace,
            rebuild_lockfiles=False,
        ),
    )

    plan = bump_pipeline._prepare_plan(context, "2.0.0")

    assert not plan.remaining_references, (
        "an excluded crate's version must not be treated as a previous version"
    )


def test_the_target_version_is_not_a_previous_version(tmp_path: Path) -> None:
    """Re-bumping to the current version leaves nothing to search for."""
    workspace = workspace_builders._make_workspace(tmp_path)
    (tmp_path / "README.md").write_text("Still at 0.1.0.\n", encoding="utf-8")
    configuration = workspace_builders._make_config(documentation_globs=("README.md",))
    context = bump._initialize_bump_context(
        tmp_path,
        bump.BumpOptions(
            configuration=configuration,
            workspace=workspace,
            rebuild_lockfiles=False,
        ),
    )

    plan = bump_pipeline._prepare_plan(context, "0.1.0")

    assert not plan.remaining_references, (
        "the target version must be subtracted from the previous versions"
    )


def _stage_for(tmp_path: Path, *, rebuild: bool | None) -> LockfileStage:
    """Return the lockfile stage for a no-work bump.

    The recording repository replaces Cargo: the workspace has no lockfile, and
    a real adapter would try to plan one from a manifest that is not valid Cargo.

    Returns
    -------
    LockfileStage
        The stage recorded for a bump that changes no manifest.
    """
    workspace = workspace_builders._make_workspace(tmp_path)
    configuration = workspace_builders._make_config()
    options = bump.BumpOptions(
        configuration=configuration,
        workspace=workspace,
        rebuild_lockfiles=rebuild,
        lockfile_repository=RecordingLockfileRepository(),
    )
    context = bump._initialize_bump_context(tmp_path, options)
    changes = bump_pipeline._run_pipeline(context, "0.1.0")
    return changes.lockfile_stage


def test_lockfile_stage_is_disabled_when_regeneration_is_off(tmp_path: Path) -> None:
    """A disabled configuration reports the disabled stage."""
    assert _stage_for(tmp_path, rebuild=False) is LockfileStage.DISABLED, (
        "an explicit opt-out must report DISABLED"
    )


def test_lockfile_stage_is_skipped_when_no_manifest_changed(tmp_path: Path) -> None:
    """An enabled configuration with no manifest change reports the skip."""
    assert _stage_for(tmp_path, rebuild=None) is LockfileStage.SKIPPED, (
        "no manifest change must report SKIPPED"
    )


def test_changes_from_plan_defaults_to_the_disabled_stage(tmp_path: Path) -> None:
    """A projection without a stage argument reports the disabled stage."""
    root = tmp_path.resolve()
    builder = bump_plan_builder.PlanBuilder(root=root)
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    changes = bump_plan.changes_from_plan(plan)

    assert changes.lockfile_stage is LockfileStage.DISABLED, (
        "the default stage must be DISABLED so existing callers stay correct"
    )


def test_remaining_reference_records_its_origin() -> None:
    """The remaining-reference record names the file, line, and version."""
    reference = bump_preview.RemainingReference(
        path=Path("/ws/README.md"), line=12, version="0.1.0"
    )

    assert (reference.path.name, reference.line, reference.version) == (
        "README.md",
        12,
        "0.1.0",
    ), "the record must carry its origin intact"
