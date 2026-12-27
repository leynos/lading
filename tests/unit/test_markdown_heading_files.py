"""Contract tests for the Markdown file set the heading contract scans.

``markdownlint-cli2`` lints tracked and non-ignored untracked Markdown, minus
the ``ignores`` in ``.markdownlint-cli2.jsonc``.
``tests/helpers/markdown_headings_files.py`` supplies that population, and
these tests hold it to the linter's own selection: the configured ignores, the
JSONC comment syntax, an unstaged deletion, and the repository-wide scan that
the shape detector in ``tests/helpers/markdown_numeric_headings.py`` runs over
it. The detector's own rules are covered by
``tests/unit/test_markdown_heading_shapes.py``.
"""

import json
import shutil
from pathlib import Path

import pytest

from tests.helpers import test_commands
from tests.helpers.markdown_headings_files import (
    discovered_markdown,
    ignores,
    is_ignored,
    strip_json_comments,
)
from tests.helpers.markdown_numeric_headings import scan_markdown

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _git(repository: Path, *arguments: str) -> None:
    """Run one Git command in ``repository``, failing the test on error."""
    completed = test_commands.run(
        ["git", *arguments],
        cwd=repository,
        timeout=30,
    )
    assert completed.exit_code == 0, (
        f"git {' '.join(arguments)} failed:\n{completed.stdout}{completed.stderr}"
    )


def _is_worktree_root(root: Path) -> bool:
    """Return whether ``root`` is itself a Git work-tree root.

    mutmut copies the suite into ``mutants/``, which is inside the real work
    tree but not its root. Discovery there would see no tracked Markdown, so
    the repository-wide tests skip rather than passing vacuously.

    Returns
    -------
    bool
        Whether ``root`` is the top level of its work tree.
    """
    if shutil.which("git") is None:
        return False
    completed = test_commands.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        timeout=30,
    )
    if not completed.ok:
        return False
    return Path(completed.stdout.strip()).resolve() == root.resolve()


_SKIP_OUTSIDE_WORKTREE = pytest.mark.skipif(
    not _is_worktree_root(REPOSITORY_ROOT),
    reason="the Markdown file set comes from Git, so this needs the work-tree root",
)


def test_json_comments_are_stripped_before_parsing() -> None:
    """A ``.jsonc`` comment must not break the configuration read."""
    text = (
        '{\n  // line comment\n  "ignores": ["memories/**"],\n'
        '  /* block comment */\n  "config": {"MD013": {"line_length": '
        "80}}\n}\n"
    )

    parsed = json.loads(strip_json_comments(text))

    assert parsed["ignores"] == ["memories/**"], "the comment must not survive"


def test_a_comment_marker_inside_a_string_is_preserved() -> None:
    """``//`` inside a JSON string is data, not a comment."""
    text = '{"ignores": ["https://example.test/**"]}'

    parsed = json.loads(strip_json_comments(text))

    assert parsed["ignores"] == ["https://example.test/**"], (
        "the URL must survive comment stripping"
    )


@pytest.mark.parametrize(
    "relative",
    [
        "memories/notes.md",
        "CRUSH.md",
        ".venv/lib/x.md",
        "pkg/node_modules/x.md",
    ],
)
def test_configured_ignores_are_excluded(relative: str) -> None:
    """The detector skips exactly what the linter is configured to skip."""
    assert is_ignored(relative, ignores(REPOSITORY_ROOT)) is True, (
        f"{relative} must be excluded by the Markdownlint ignores"
    )


@pytest.mark.parametrize(
    "relative",
    ["docs/developers-guide.md", "docs/lading-design.md", "README.md"],
)
def test_ordinary_markdown_is_not_excluded(relative: str) -> None:
    """A guide is linted, so the detector must read it."""
    assert is_ignored(relative, ignores(REPOSITORY_ROOT)) is False, (
        f"{relative} is linted and must not be excluded"
    )


@_SKIP_OUTSIDE_WORKTREE
def test_the_discovered_markdown_set_is_not_empty() -> None:
    """An empty discovery would make the repository-wide check vacuous."""
    paths = discovered_markdown(REPOSITORY_ROOT)

    assert paths, "Git discovered no Markdown, so the contract proves nothing"
    assert "docs/developers-guide.md" in paths, (
        "the developer guide must be in the discovered set"
    )


@_SKIP_OUTSIDE_WORKTREE
def test_the_repository_markdown_has_no_digit_led_heading_defects() -> None:
    """No tracked or non-ignored Markdown carries the manufactured-heading shape."""
    violations = scan_markdown(
        REPOSITORY_ROOT,
        discovered_markdown(REPOSITORY_ROOT),
        ignores(REPOSITORY_ROOT),
    )

    assert not violations, (
        "Markdown contains digit-led headings that read as ATX headings:\n"
        + "\n".join(violations)
    )


def test_a_tracked_file_deleted_from_the_tree_is_not_read(tmp_path: Path) -> None:
    """An unstaged deletion leaves an index entry with no file behind it.

    Reading the phantom path would raise ``FileNotFoundError`` and fail the
    gate on an ordinary edit, so discovery drops it. A dangling symlink is
    still kept and fails at the read, which is the behaviour this must not
    swallow.
    """
    assert shutil.which("git") is not None, "git executable not found on PATH"
    _git(tmp_path, "init")
    kept = tmp_path / "kept.md"
    gone = tmp_path / "gone.md"
    kept.write_text("# Kept\n", encoding="utf-8")
    gone.write_text("# Gone\n", encoding="utf-8")
    _git(tmp_path, "add", "kept.md", "gone.md")
    gone.unlink()

    paths = discovered_markdown(tmp_path)

    assert paths == ["kept.md"], f"only the readable file may remain: {paths}"


def test_an_injected_defect_in_a_temporary_repository_is_reported(
    tmp_path: Path,
) -> None:
    """The scanner fails on a real repository carrying the shape.

    This is the negative control for the repository-wide check: the same code
    path, over a repository whose only difference is the offending line.
    """
    assert shutil.which("git") is not None, "git executable not found on PATH"
    _git(tmp_path, "init")
    (tmp_path / "doc.md").write_text(
        "# Document\n\nProse about the cache (issue\n# 252)). Tail.\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "doc.md")

    violations = scan_markdown(tmp_path, discovered_markdown(tmp_path), ())

    assert len(violations) == 1, f"expected exactly one violation: {violations}"
    assert violations[0].startswith("doc.md:4: # 252)). Tail."), (
        f"the violation must name the injected line: {violations[0]}"
    )


def test_discovery_reports_a_failed_git_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory outside Git must not masquerade as an empty file set."""
    monkeypatch.delenv("GIT_DIR", raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(RuntimeError, match=r"ls-files.*failed with exit code"):
        discovered_markdown(tmp_path)
