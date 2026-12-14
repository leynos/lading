"""Contract tests for digit-led ATX headings in the repository's Markdown.

``make fmt`` runs ``mdtablefix --wrap`` before ``markdownlint-cli2 --fix``.
When a prose paragraph carries a bare issue reference such as ``(issue #252)``
and the wrap falls immediately before the ``#``, the next line begins with
``#252``. The linter reads that as an ATX heading with a missing space, and its
``MD018`` autofix rewrites it to ``# 252)``: a real heading that changes the
paragraph's meaning for every renderer.

These tests hold the detector in ``tests/helpers/markdown_numeric_headings.py``
to the shape that matters, then run it over the repository. A digit-led heading
is accepted only when it follows a blank line and matches a numbered-section
form; fenced code and HTML comments are skipped.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.helpers.markdown_numeric_headings import (
    discovered_markdown,
    ignores,
    is_ignored,
    numbered_section_violations,
    scan_markdown,
    strip_json_comments,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

GIT_BINARY = shutil.which("git")


def _git(repository: Path, *arguments: str) -> None:
    """Run one Git command in ``repository``, failing the test on error."""
    assert GIT_BINARY is not None, "git executable not found on PATH"
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [GIT_BINARY, *arguments],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert completed.returncode == 0, (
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
    if GIT_BINARY is None:
        return False
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [GIT_BINARY, "-C", str(root), "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode != 0:
        return False
    return Path(completed.stdout.strip()).resolve() == root.resolve()


_SKIP_OUTSIDE_WORKTREE = pytest.mark.skipif(
    not _is_worktree_root(REPOSITORY_ROOT),
    reason="the Markdown file set comes from Git, so this needs the work-tree root",
)


@pytest.mark.parametrize(
    "text",
    [
        "1. Overview",
        "4a. Title",
        "1.2. Step",
        "7.6.5. Caller",
        "11) References",
        "0.1: command.run_sync",
        "7.1 A bounded policy",
        "5.2-5.4 Adopt the abstraction",
        "2026-11-22: Issue #256 artefact layout",
    ],
)
def test_numbered_section_shapes_are_accepted(text: str) -> None:
    """Every numbered form the repository uses is not a violation."""
    lines = ["# Document", "", f"## {text}", "", "Prose."]

    assert not numbered_section_violations(lines), (
        f"{text!r} is a legitimate numbered heading"
    )


@pytest.mark.parametrize(
    "text",
    ["252)).", "358 and open", "252) and then more text"],
)
def test_unnumbered_digit_headings_are_violations(text: str) -> None:
    """A stray bracketed issue number is not a numbered section."""
    lines = ["# Document", "", f"## {text}", "", "Prose."]

    assert numbered_section_violations(lines) == [(3, f"## {text}")], (
        f"{text!r} must be reported as a manufactured heading"
    )


def test_a_digit_heading_after_prose_is_a_violation() -> None:
    """The defect shape: a wrap leaves ``# 252)`` at the start of a line."""
    lines = [
        "# Document",
        "",
        "Compiler-cache instrumentation is opt-in (issue",
        "# 252)). See the user guide.",
    ]

    assert numbered_section_violations(lines) == [
        (4, "# 252)). See the user guide."),
    ], "a digit-led heading following prose must be reported"


def test_a_digit_heading_after_a_blank_line_is_still_a_violation() -> None:
    """A stray heading does not become legitimate by gaining a blank line."""
    lines = ["# Document", "", "# 252)). See the user guide.", ""]

    assert numbered_section_violations(lines) == [
        (3, "# 252)). See the user guide.")
    ], "the numbered-section shape, not the blank line, decides"


def test_a_heading_on_the_first_line_is_checked_against_the_shape() -> None:
    """The first line counts as following a blank line."""
    assert numbered_section_violations(["# 252))."]) == [(1, "# 252)).")], (
        "a digit-led first line must still match a numbered shape"
    )


@pytest.mark.parametrize(
    "fence",
    ["```plaintext", "~~~text", "````markdown"],
    ids=["backticks", "tildes", "long-backticks"],
)
def test_digit_lines_inside_a_fence_are_ignored(fence: str) -> None:
    """Fenced code may begin a line with a digit-led heading."""
    closer = fence[:3]
    lines = ["# Document", "", fence, "# 358 and open", "# 252)).", closer, ""]

    assert not numbered_section_violations(lines), (
        f"{fence!r} content is code, not headings"
    )


def test_an_unterminated_fence_hides_everything_after_it() -> None:
    """An unclosed fence runs to the end, as CommonMark specifies."""
    lines = ["# Document", "", "```bash", "# 1. not a heading", "# 252))."]

    assert not numbered_section_violations(lines), (
        "an unclosed fence consumes the remainder"
    )


def test_scanning_resumes_after_a_list_contained_fence_closes() -> None:
    """A closing delimiter inside a list item ends only its own fence.

    The four-space closing delimiter belongs to the two-column list item, so
    the fence ends there and the malformed heading after it is still reported.
    Treating that closer as part of the fence would hide the defect.
    """
    lines = [
        "# Document",
        "",
        "- ```text",
        "  sample",
        "    ```",
        "",
        "# 252)). Tail.",
    ]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the fence ends with its list item, not after the following heading"
    )


def test_a_linked_reference_continuation_is_accepted() -> None:
    """The remedy shape begins with ``[``, which is not a heading."""
    lines = [
        "# Document",
        "",
        "Compiler-cache instrumentation is opt-in (issue",
        "[#252](https://github.com/leynos/lading/issues/252)). See the guide.",
    ]

    assert not numbered_section_violations(lines), (
        "a linked reference cannot become a heading"
    )


def test_a_heading_inside_an_html_comment_is_ignored() -> None:
    """A commented-out heading is raw HTML, not what the renderer sees."""
    lines = ["# Document", "", "<!--", "# 1. Draft", "# 252)).", "-->", ""]

    assert not numbered_section_violations(lines), (
        "an HTML comment hides its contents from the linter"
    )


def test_a_defect_after_an_html_comment_is_reported() -> None:
    """Comment tracking resumes once the closing delimiter is read."""
    lines = ["# Document", "", "<!--", "# 1. Draft", "-->", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the heading after the comment is not hidden by it"
    )


def test_a_one_line_html_comment_does_not_hide_later_lines() -> None:
    """A comment opened and closed on one line ends there."""
    lines = ["# Document", "", "<!-- note -->", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(5, "# 252)). Tail.")], (
        "a closed comment must not extend past its own line"
    )


def test_an_unterminated_html_comment_hides_the_remainder() -> None:
    """An unclosed comment runs to the end, as CommonMark specifies."""
    lines = ["# Document", "", "<!--", "# 252)). Tail."]

    assert not numbered_section_violations(lines), (
        "an unclosed comment consumes the remainder"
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
    assert GIT_BINARY is not None, "git executable not found on PATH"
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
    assert GIT_BINARY is not None, "git executable not found on PATH"
    _git(tmp_path, "init")
    (tmp_path / "doc.md").write_text(
        "# Document\n\nProse about the cache (issue\n# 252)). Tail.\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "doc.md")

    violations = scan_markdown(tmp_path, discovered_markdown(tmp_path), ())

    assert len(violations) == 1, violations
    assert violations[0].startswith("doc.md:4: # 252)). Tail."), violations[0]
