"""Unit tests for the advisory and stage reporting added for issue #452."""

from pathlib import Path

import pytest

from lading.commands import bump_diff, bump_output
from lading.commands.bump_output import LockfileStage
from lading.commands.bump_preview import (
    DocumentationPreview,
    RemainingReference,
)

_ROOT = Path("/ws")


def _reference(name: str, line: int, version: str = "0.1.0") -> RemainingReference:
    """Return a remaining reference rooted at the synthetic workspace."""
    return RemainingReference(path=_ROOT / name, line=line, version=version)


def _render(changes: bump_output.BumpChanges, *, dry_run: bool = False) -> str:
    """Return the rendered summary for ``changes``."""
    return bump_output._format_result_message(
        changes, "1.2.3", dry_run=dry_run, workspace_root=_ROOT
    )


def test_remaining_references_render_under_a_heading_per_version() -> None:
    """References are grouped by version and listed as ``path:line``."""
    changes = bump_output.BumpChanges(
        manifests=(_ROOT / "Cargo.toml",),
        remaining_references=(
            _reference("README.md", 12),
            _reference("docs/users-guide.md", 88),
        ),
    )

    rendered = _render(changes)

    assert (
        "Remaining references to 0.1.0 (review by hand):\n"
        "- README.md:12\n"
        "- docs/users-guide.md:88"
    ) in rendered, f"the advisory block must be present; got:\n{rendered}"


def test_several_versions_render_in_sorted_groups() -> None:
    """Each previous version gets its own heading, in sorted order."""
    changes = bump_output.BumpChanges(
        remaining_references=(
            _reference("README.md", 4, "0.2.0"),
            _reference("README.md", 2, "0.1.0"),
        )
    )

    rendered = _render(changes)

    first = rendered.index("Remaining references to 0.1.0")
    second = rendered.index("Remaining references to 0.2.0")
    assert first < second, f"version groups must sort; got:\n{rendered}"
    assert "- README.md:2" in rendered, "the 0.1.0 hit must be listed"
    assert "- README.md:4" in rendered, "the 0.2.0 hit must be listed"


def test_the_advisory_appears_in_dry_runs() -> None:
    """A dry run shows the survivors without changing any message."""
    changes = bump_output.BumpChanges(
        manifests=(_ROOT / "Cargo.toml",),
        remaining_references=(_reference("README.md", 3),),
    )

    assert "Remaining references to 0.1.0" in _render(changes, dry_run=True), (
        "the advisory must be shown in a dry run"
    )


def test_the_advisory_appears_with_no_manifest_changes() -> None:
    """A same-version rerun still reports survivors."""
    changes = bump_output.BumpChanges(
        remaining_references=(_reference("README.md", 3),),
        documentation_checked=1,
    )

    rendered = _render(changes)

    assert rendered.startswith("No manifest changes required"), (
        f"the no-change message must still lead; got:\n{rendered}"
    )
    assert "Remaining references to 0.1.0" in rendered, (
        f"the advisory must follow the no-change message; got:\n{rendered}"
    )


def test_no_survivors_leave_the_summary_unchanged() -> None:
    """Without survivors, the summary keeps its established shape."""
    changes = bump_output.BumpChanges(manifests=(_ROOT / "Cargo.toml",))

    assert (
        _render(changes) == "Updated version to 1.2.3 in 1 manifest(s):\n- Cargo.toml"
    ), "an empty advisory must not add a blank line or heading"


@pytest.mark.parametrize("checked", [0, 2], ids=["zero-files", "two-files"])
def test_the_no_change_message_reports_the_checked_count(checked: int) -> None:
    """A pass that ran states its count, including when it matched no file."""
    message = bump_output._format_no_changes_message(
        "1.2.3",
        dry_run=False,
        documentation_checked=checked,
        lockfile_stage=LockfileStage.SKIPPED,
    )

    assert f"Documentation pass checked {checked} file(s)" in message, (
        f"the message must state the checked count; got {message!r}"
    )
    assert "lockfile regeneration skipped" in message, (
        f"the message must state the lockfile skip; got {message!r}"
    )


def test_a_caller_that_never_ran_the_pass_omits_the_clause() -> None:
    """``None`` keeps the established no-change sentence for non-pipeline callers."""
    message = bump_output._format_no_changes_message(
        "1.2.3", dry_run=False, documentation_checked=None
    )

    assert message == "No manifest changes required; all versions already 1.2.3.", (
        f"a caller that never ran the pass must not gain a clause; got {message!r}"
    )


_STAGE_CLAUSES = {
    LockfileStage.SKIPPED: (
        "lockfile regeneration skipped because no manifest changed."
    ),
    LockfileStage.DISABLED: "lockfile regeneration disabled.",
    LockfileStage.REGENERATED: "lockfile regeneration reported destinations.",
}


@pytest.mark.parametrize("stage", list(_STAGE_CLAUSES))
def test_the_no_change_message_reports_the_lockfile_stage(
    stage: LockfileStage,
) -> None:
    """Each stage renders its own exact clause and no other stage's."""
    message = bump_output._format_no_changes_message(
        "1.2.3",
        dry_run=True,
        documentation_checked=1,
        lockfile_stage=stage,
    )

    assert message.startswith("Dry run; no manifest changes required"), (
        f"the dry-run prefix must be kept; got {message!r}"
    )
    for other, clause in _STAGE_CLAUSES.items():
        assert (clause in message) is (other is stage), (
            f"stage {stage.name} must render only its own clause; got {message!r}"
        )


def test_the_no_change_defaults_keep_the_old_sentence() -> None:
    """Callers that pass no metadata keep the established no-change sentence."""
    assert (
        bump_output._format_no_changes_message("1.2.3", dry_run=False)
        == "No manifest changes required; all versions already 1.2.3."
    ), "the default call must not gain a new clause"


def test_the_no_diff_sentence_states_what_was_checked() -> None:
    """An empty documentation diff names the fences and the checked count."""
    rendered = bump_diff.format_documentation_diff([], _ROOT, checked=2)

    assert rendered == (
        "No TOML fence or Cargo command needed updating in 2 documentation file(s)."
    ), f"the no-diff sentence must state the count; got {rendered!r}"


def test_the_no_diff_sentence_agrees_with_the_previews() -> None:
    """An unchanged preview list renders the same no-diff sentence."""
    unchanged = DocumentationPreview(
        path=_ROOT / "README.md",
        original='alpha = "1.2.3"\n',
        proposed='alpha = "1.2.3"\n',
    )

    assert bump_diff.format_documentation_diff([unchanged], _ROOT, checked=1) == (
        "No TOML fence or Cargo command needed updating in 1 documentation file(s)."
    ), "an unchanged preview must render the no-diff sentence, not a diff"
