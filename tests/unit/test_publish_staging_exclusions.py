"""Copy-filter tests for ``publish.stage_exclude`` (issue #262).

Staging copies the entire workspace, so a populated ``target/`` or ``.git``
makes the copy cost depend on what happens to be in the tree rather than on
the sources being packaged. These tests exercise the copy filter itself,
including the ``**/`` spellings. The staging boundary that applies the
default and reports rejected patterns lives in
:mod:`tests.unit.test_publish_staging_boundary`.
"""

from pathlib import Path

import pytest

from lading import stage_exclude_policy
from lading.commands import publish_staging_tree

_POPULATED_PATHS = (
    "Cargo.toml",
    "crates/alpha/Cargo.toml",
    "crates/alpha/src/lib.rs",
    ".git/config",
    "crates/alpha/.git/config",
    "target/debug/artifact",
    "venv/marker",
    "crates/alpha/venv/marker",
    "crates/venv/marker",
)

#: Each row is ``(patterns, paths that must be gone, paths that must remain)``.
_FILTER_CASES = (
    pytest.param(
        (".git",),
        (".git", "crates/alpha/.git"),
        ("crates/alpha/Cargo.toml", "target/debug/artifact"),
        id="basename-any-depth",
    ),
    pytest.param(
        ("venv",),
        ("venv", "crates/alpha/venv", "crates/venv"),
        ("target/debug/artifact",),
        id="basename-matches-at-any-depth",
    ),
    pytest.param(
        ("crates/alpha/venv",),
        ("crates/alpha/venv",),
        ("venv/marker",),
        id="anchored-at-root",
    ),
    pytest.param(
        ("crates/*/lib.rs",),
        ("crates/alpha/src/lib.rs",),
        ("crates/alpha/Cargo.toml",),
        id="wildcard-spans-separators",
    ),
    pytest.param(
        ("**/venv",),
        ("venv", "crates/alpha/venv"),
        ("target/debug/artifact",),
        id="leading-double-star",
    ),
    pytest.param(
        ("**/alpha/venv",),
        ("crates/alpha/venv",),
        ("venv/marker",),
        id="leading-double-star-path",
    ),
    pytest.param(
        ("crates/**/venv",),
        ("crates/alpha/venv",),
        ("crates/venv/marker",),
        id="interior-double-star-needs-separator",
    ),
    pytest.param(
        (),
        (),
        (".git/config", "venv/marker", "target/debug/artifact"),
        id="empty-list-copies-everything",
    ),
)


def _populate_workspace(root: Path) -> None:
    """Create a workspace tree with sources, build output, and git metadata."""
    for relative in _POPULATED_PATHS:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("marker\n", encoding="utf-8")


def _copy_with_exclusions(tmp_path: Path, stage_exclude: tuple[str, ...]) -> Path:
    """Copy a populated workspace and return the staged root."""
    workspace_root = tmp_path / "workspace"
    _populate_workspace(workspace_root)
    build_directory = tmp_path / "staging"
    build_directory.mkdir()
    return publish_staging_tree.copy_workspace_tree(
        workspace_root,
        build_directory,
        preserve_symlinks=True,
        stage_exclude=stage_exclude,
    )


@pytest.mark.parametrize(("stage_exclude", "absent", "present"), _FILTER_CASES)
def test_copy_filter_removes_only_the_matching_paths(
    tmp_path: Path,
    stage_exclude: tuple[str, ...],
    absent: tuple[str, ...],
    present: tuple[str, ...],
) -> None:
    """A pattern removes its matches and leaves every other entry in place."""
    staging_root = _copy_with_exclusions(tmp_path, stage_exclude)

    survivors = [relative for relative in absent if (staging_root / relative).exists()]
    losses = [
        relative for relative in present if not (staging_root / relative).exists()
    ]

    assert not survivors, (
        f"patterns {stage_exclude!r} must remove {survivors!r} from the copy"
    )
    assert not losses, f"patterns {stage_exclude!r} must keep {losses!r} in the copy"


def test_filtering_preserves_symlinks(tmp_path: Path) -> None:
    """Excluding entries must not change how symlinks are copied."""
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    (workspace_root / "data.txt").write_text("payload", encoding="utf-8")
    (workspace_root / "alias.txt").symlink_to("data.txt")
    ignored = workspace_root / "ignored"
    ignored.mkdir()
    (ignored / "marker").write_text("marker", encoding="utf-8")
    build_directory = tmp_path / "staging"
    build_directory.mkdir()

    staging_root = publish_staging_tree.copy_workspace_tree(
        workspace_root,
        build_directory,
        preserve_symlinks=True,
        stage_exclude=("ignored",),
    )

    staged_alias = staging_root / "alias.txt"
    assert staged_alias.is_symlink(), "filtering must not dereference a symlink"
    assert staged_alias.read_text(encoding="utf-8") == "payload", (
        "the preserved symlink must resolve inside the staged tree"
    )
    assert not (staging_root / "ignored").exists(), (
        "the excluded directory must not appear in the staged tree"
    )


def test_normalize_stage_exclude_rejects_a_bare_string() -> None:
    """A single string is a character sequence, not one pattern."""
    with pytest.raises(stage_exclude_policy.StageExcludeError) as excinfo:
        stage_exclude_policy.normalize_stage_exclude("target")

    assert "not a single string" in str(excinfo.value), (
        "the rejection must explain that a sequence is required"
    )
