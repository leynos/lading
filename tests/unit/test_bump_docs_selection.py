"""Selection tests for documentation globs and exclusions in a bump.

The inclusion expansion and the exclusion expansion share one confined glob
policy. Exclusions are subtracted after expansion, an unmatched or
directory-only pattern removes nothing, and the returned updates are sorted by
display path.
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path, PurePosixPath

import pytest

from lading import config as config_module
from lading.commands import bump_docs
from lading.utils.confinement import UnsafeBumpTargetError

if typ.TYPE_CHECKING:
    from lading.utils.confinement import ConfinedPath


def _write_document(root: Path, relative: str, version: str = "0.1.0") -> None:
    """Write a Markdown file whose TOML fence pins ``alpha`` to ``version``."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'# Document\n\n```toml\n[dependencies]\nalpha = "{version}"\n```\n',
        encoding="utf-8",
    )


def _prepare(
    root: Path,
    *,
    globs: tuple[str, ...],
    exclude: tuple[str, ...] = (),
    reader: cabc.Callable[[ConfinedPath], str] | None = None,
) -> list[str]:
    """Return the display paths prepared for rewriting."""
    request = bump_docs.DocumentationUpdateRequest(
        target_version="1.2.3",
        updated_crates=frozenset({"alpha"}),
        read_source=reader or (lambda path: path.path.read_text(encoding="utf-8")),
    )
    updates = bump_docs.prepare_documentation_updates(
        root,
        config_module.DocumentationConfig(globs=globs, exclude=exclude),
        request,
    )
    return [PurePosixPath(*path.parts).as_posix() for path, _content in updates]


def test_exclude_removes_immediate_migration_guides_but_keeps_nested_files(
    tmp_path: Path,
) -> None:
    """An immediate-guide exclusion does not reach a nested archive guide."""
    for relative in (
        "README.md",
        "docs/guide.md",
        "docs/v0-1-0-migration-guide.md",
        "docs/archive/v0-0-1-migration-guide.md",
    ):
        _write_document(tmp_path, relative)

    selected = _prepare(
        tmp_path,
        globs=("README.md", "docs/**/*.md"),
        exclude=("docs/*-migration-guide.md",),
    )

    assert selected == [
        "README.md",
        "docs/archive/v0-0-1-migration-guide.md",
        "docs/guide.md",
    ], "only immediate migration guides may be excluded"


def test_recursive_exclude_removes_nested_migration_guides(tmp_path: Path) -> None:
    """A recursive exclusion reaches guides at every depth."""
    for relative in (
        "docs/guide.md",
        "docs/v0-1-0-migration-guide.md",
        "docs/archive/v0-0-1-migration-guide.md",
    ):
        _write_document(tmp_path, relative)

    selected = _prepare(
        tmp_path,
        globs=("docs/**/*.md",),
        exclude=("docs/**/*-migration-guide.md",),
    )

    assert selected == ["docs/guide.md"], "every migration guide must be excluded"


def test_unmatched_exclude_changes_nothing(tmp_path: Path) -> None:
    """An exclusion pattern that matches nothing is a no-op."""
    _write_document(tmp_path, "README.md")
    _write_document(tmp_path, "docs/guide.md")

    selected = _prepare(
        tmp_path,
        globs=("README.md", "docs/**/*.md"),
        exclude=("docs/missing-*.md",),
    )

    assert selected == ["README.md", "docs/guide.md"], (
        "an unmatched exclusion must leave every included file selected"
    )


def test_overlapping_inclusions_are_excluded_once(tmp_path: Path) -> None:
    """A file selected by two globs is removed by one exclusion."""
    _write_document(tmp_path, "README.md")
    _write_document(tmp_path, "other.md")

    selected = _prepare(
        tmp_path,
        globs=("README.md", "*.md"),
        exclude=("README.md",),
    )

    assert selected == ["other.md"], (
        "the overlapping exclusion must leave the sibling once"
    )


@pytest.mark.parametrize("pattern", ["docs", "docs/"])
def test_directory_only_exclude_does_not_remove_descendants(
    tmp_path: Path, pattern: str
) -> None:
    """A directory name or selector excludes no regular file beneath it."""
    _write_document(tmp_path, "docs/guide.md")

    selected = _prepare(
        tmp_path,
        globs=("docs/**/*.md",),
        exclude=(pattern,),
    )

    assert selected == ["docs/guide.md"], (
        f"the directory-only exclusion {pattern!r} must not remove descendants"
    )


def test_excluded_files_are_not_read(tmp_path: Path) -> None:
    """Selection subtracts the exclusion before any file is read."""
    _write_document(tmp_path, "README.md")
    _write_document(tmp_path, "docs/guide.md")
    read_paths: list[str] = []

    def record_read(path: ConfinedPath) -> str:
        """Record the relative path, then return its text."""
        read_paths.append(PurePosixPath(*path.parts).as_posix())
        return path.path.read_text(encoding="utf-8")

    selected = _prepare(
        tmp_path,
        globs=("README.md", "docs/**/*.md"),
        exclude=("docs/guide.md",),
        reader=record_read,
    )

    assert selected == ["README.md"], "the guide must not be selected"
    assert read_paths == ["README.md"], "the excluded guide must not be read"


def test_updates_are_sorted_by_display_path(tmp_path: Path) -> None:
    """Returned updates sort by display path regardless of glob order."""
    _write_document(tmp_path, "README.md")
    _write_document(tmp_path, "docs/zeta.md")
    _write_document(tmp_path, "docs/alpha.md")

    selected = _prepare(
        tmp_path,
        globs=("docs/**/*.md", "README.md"),
    )

    assert selected == ["README.md", "docs/alpha.md", "docs/zeta.md"], (
        "updates must be sorted by display path"
    )


def test_unchanged_files_are_not_reported(tmp_path: Path) -> None:
    """A selected file already at the target version produces no update."""
    _write_document(tmp_path, "README.md", version="1.2.3")
    _write_document(tmp_path, "docs/guide.md")

    selected = _prepare(tmp_path, globs=("README.md", "docs/**/*.md"))

    assert selected == ["docs/guide.md"], (
        "a file with no changed fence must not be prepared for writing"
    )


@pytest.mark.parametrize(
    "pattern",
    ["../outside/*.md", "/absolute/*.md"],
    ids=["parent-traversal", "absolute"],
)
def test_unsafe_exclude_pattern_is_rejected(tmp_path: Path, pattern: str) -> None:
    """An exclusion pattern outside the workspace is rejected before reads."""
    _write_document(tmp_path, "README.md")

    with pytest.raises(UnsafeBumpTargetError):
        _prepare(
            tmp_path,
            globs=("README.md",),
            exclude=(pattern,),
        )
