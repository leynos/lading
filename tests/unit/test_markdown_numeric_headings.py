"""Contract tests for digit-led ATX headings in the repository's Markdown.

``make fmt`` runs ``mdtablefix --wrap`` before ``markdownlint-cli2 --fix``.
When a prose paragraph carries a bare issue reference such as ``(issue #252)``
and the wrap falls immediately before the ``#``, the next line begins with
``#252``. The linter reads that as an ATX heading with a missing space, and its
``MD018`` autofix rewrites it to ``# 252)``: a real heading that changes the
paragraph's meaning for every renderer.

These tests reject that shape. A digit-led ATX heading is accepted only when it
follows a blank line and matches the repository's numbered-section forms, such
as ``1. Overview``, ``4a. Title``, ``1.2. Step``, or the dated
``2026-11-22:`` addendum form. Fenced code is skipped with the CommonMark
scanner the tested-example loader already uses.

The file set is the one ``markdownlint-cli2`` sees: tracked and non-ignored
untracked Markdown, minus the ``ignores`` in ``.markdownlint-cli2.jsonc``.
"""

import json
import re
import shutil
import subprocess
import typing as typ
from pathlib import Path, PurePosixPath

import pytest

from tests.helpers.markdown_fence_scan import unmarked_fence_end

if typ.TYPE_CHECKING:
    import collections.abc as cabc

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MARKDOWNLINT_CONFIG = ".markdownlint-cli2.jsonc"

GIT_BINARY = shutil.which("git")

#: A digit-led ATX heading, with at most three leading spaces as CommonMark
#: allows. The captured text starts with a digit, which is what makes the line
#: a candidate rather than an ordinary heading.
_CANDIDATE = re.compile(r"^ {0,3}#{1,6}[ \t]+(?P<text>\d.*)$")

#: Numbered section headings that end a number run with punctuation:
#: ``1. Overview``, ``4a. Title``, ``1.2. Step``, ``7.6.5. Caller``,
#: ``1) Design``, ``0.1: text``. The first number is capped at two digits so a
#: wrapped issue number such as ``252)`` cannot pass as a section number.
_TERMINATED_SECTION = re.compile(r"^\d{1,2}[A-Za-z]?(?:[.-]\d+[A-Za-z]?)*[.):][ \t]+\S")
#: Unpunctuated dotted headings: ``7.1 A bounded policy``,
#: ``5.2-5.4 Adopt the abstraction``.
_DOTTED_SECTION = re.compile(r"^\d{1,2}(?:[.-]\d+)+[ \t]+\S")
#: Dated addendum headings used by the architectural decision records:
#: ``2026-11-22: Issue #256 artefact layout``.
_DATED_SECTION = re.compile(r"^\d{4}-\d{2}-\d{2}[.:]?[ \t]+\S")

_SECTION_SHAPES = (_TERMINATED_SECTION, _DOTTED_SECTION, _DATED_SECTION)

#: Why a violation is reported, quoted in every failure message.
_HINT = (
    "a line beginning '# ' plus digits is read as an ATX heading; write the "
    "reference as a link, such as "
    "[#252](https://github.com/leynos/lading/issues/252), or keep the number "
    "away from the start of a wrapped line"
)


type Violation = tuple[int, str]


def _strip_json_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments that sit outside JSON strings.

    Returns
    -------
    str
        The text with comments replaced by nothing, ready for :mod:`json`.
    """
    stripped: list[str] = []
    index = 0
    in_string = False
    while index < len(text):
        character = text[index]
        if in_string:
            stripped.append(character)
            if character == "\\":
                stripped.append(text[index + 1])
                index += 2
                continue
            if character == '"':
                in_string = False
            index += 1
            continue
        if character == '"':
            in_string = True
            stripped.append(character)
            index += 1
            continue
        if text.startswith("//", index):
            newline = text.find("\n", index)
            index = len(text) if newline == -1 else newline
            continue
        if text.startswith("/*", index):
            closing = text.find("*/", index + 2)
            index = len(text) if closing == -1 else closing + 2
            continue
        stripped.append(character)
        index += 1
    return "".join(stripped)


def _ignores(root: Path) -> tuple[str, ...]:
    """Return the ``ignores`` globs from the Markdownlint configuration.

    Returns
    -------
    tuple[str, ...]
        The ignore patterns, in configuration order.
    """
    text = (root / MARKDOWNLINT_CONFIG).read_text(encoding="utf-8")
    configuration = typ.cast(
        "dict[str, object]", json.loads(_strip_json_comments(text))
    )
    patterns = configuration.get("ignores", [])
    assert isinstance(patterns, list), "ignores must be a JSON array"
    return tuple(typ.cast("list[str]", patterns))


def _is_ignored(relative: str, patterns: cabc.Sequence[str]) -> bool:
    """Return whether ``relative`` matches one of ``patterns``.

    The patterns are gitignore-style globs read by ``markdownlint-cli2``;
    :meth:`PurePosixPath.full_match` applies them the same way, including the
    ``**`` segments.

    Returns
    -------
    bool
        Whether the path is excluded from linting.
    """
    path = PurePosixPath(relative)
    return any(path.full_match(pattern) for pattern in patterns)


def _discovered(root: Path) -> list[str]:
    """Return the Markdown files ``markdownlint-cli2`` would lint, sorted.

    Git supplies the set: tracked files plus untracked files it does not
    ignore, which is the same population ``make check-fmt`` formats.

    Returns
    -------
    list[str]
        Repository-relative POSIX paths.
    """
    assert GIT_BINARY is not None, "git executable not found on PATH"
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [
            GIT_BINARY,
            "-C",
            str(root),
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "*.md",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return sorted(name for name in completed.stdout.split("\0") if name)


def _is_numbered_section(text: str) -> bool:
    """Return whether ``text`` has one of the repository's numbered shapes."""
    return any(shape.match(text) for shape in _SECTION_SHAPES)


def _violations(lines: cabc.Sequence[str]) -> list[Violation]:
    """Return the digit-led headings in ``lines`` that must not exist.

    A candidate is reported when it follows non-blank text, or when its text
    does not match a numbered-section shape. The first line counts as following
    a blank line, as MD022 assumes.

    Parameters
    ----------
    lines : collections.abc.Sequence[str]
        The document's lines, without terminators.

    Returns
    -------
    list[Violation]
        One ``(line_number, text)`` pair per violation, numbered from one.
    """
    found: list[Violation] = []
    index = 0
    while index < len(lines):
        fence_end = unmarked_fence_end(lines, index, 0)
        if fence_end is not None:
            index = fence_end
            continue
        match = _CANDIDATE.match(lines[index])
        if match is not None:
            follows_prose = index > 0 and bool(lines[index - 1].strip())
            if follows_prose or not _is_numbered_section(match.group("text")):
                found.append((index + 1, lines[index].strip()))
        index += 1
    return found


def _messages(root: Path, relative: str, found: cabc.Iterable[Violation]) -> list[str]:
    """Render one file's violations as ``path:line: text`` messages."""
    return [
        f"{relative}:{line_number}: {text} -- {_HINT}" for line_number, text in found
    ]


def _scan(
    root: Path, paths: cabc.Iterable[str], patterns: cabc.Sequence[str]
) -> list[str]:
    """Return every violation message across ``paths``, ignoring ``patterns``."""
    messages: list[str] = []
    for relative in paths:
        if _is_ignored(relative, patterns):
            continue
        lines = (root / relative).read_text(encoding="utf-8").splitlines()
        messages.extend(_messages(root, relative, _violations(lines)))
    return messages


def _is_worktree_root(root: Path) -> bool:
    """Return whether ``root`` is itself a Git work-tree root.

    mutmut copies the suite into ``mutants/``, which is inside the real work
    tree but not its root. Discovery there would see no tracked Markdown, so
    the repository-wide test skips rather than passing vacuously.

    Returns
    -------
    bool
        Whether ``root`` is the top level of its work tree.
    """
    if GIT_BINARY is None:
        return False
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [
            GIT_BINARY,
            "-C",
            str(root),
            "rev-parse",
            "--show-toplevel",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if completed.returncode != 0:
        return False
    reported = Path(completed.stdout.strip())
    return reported.resolve() == root.resolve()


_SKIP_OUTSIDE_WORKTREE = pytest.mark.skipif(
    not _is_worktree_root(REPOSITORY_ROOT),
    reason="the Markdown file set comes from Git, so this needs the work-tree root",
)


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

    assert not _violations(lines), f"{text!r} is a legitimate numbered heading"


@pytest.mark.parametrize(
    "text",
    ["252)).", "358 and open", "252) and then more text"],
)
def test_unnumbered_digit_headings_are_violations(text: str) -> None:
    """A stray bracketed issue number is not a numbered section."""
    lines = ["# Document", "", f"## {text}", "", "Prose."]

    assert _violations(lines) == [(3, f"## {text}")], (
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

    assert _violations(lines) == [
        (4, "# 252)). See the user guide."),
    ], "a digit-led heading following prose must be reported"


def test_a_digit_heading_after_a_blank_line_is_still_a_violation() -> None:
    """A stray heading does not become legitimate by gaining a blank line."""
    lines = ["# Document", "", "# 252)). See the user guide.", ""]

    assert _violations(lines) == [(3, "# 252)). See the user guide.")], (
        "the numbered-section shape, not the blank line, decides"
    )


def test_a_heading_on_the_first_line_is_checked_against_the_shape() -> None:
    """The first line counts as following a blank line."""
    assert _violations(["# 252))."]) == [(1, "# 252)).")], (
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

    assert not _violations(lines), f"{fence!r} content is code, not headings"


def test_an_unterminated_fence_hides_everything_after_it() -> None:
    """An unclosed fence runs to the end, as CommonMark specifies."""
    lines = ["# Document", "", "```bash", "# 1. not a heading", "# 252))."]

    assert not _violations(lines), "an unclosed fence consumes the remainder"


def test_a_linked_reference_continuation_is_accepted() -> None:
    """The remedy shape begins with ``[``, which is not a heading."""
    lines = [
        "# Document",
        "",
        "Compiler-cache instrumentation is opt-in (issue",
        "[#252](https://github.com/leynos/lading/issues/252)). See the guide.",
    ]

    assert not _violations(lines), "a linked reference cannot become a heading"


def test_json_comments_are_stripped_before_parsing() -> None:
    """A ``.jsonc`` comment must not break the configuration read."""
    text = (
        '{\n  // line comment\n  "ignores": ["memories/**"],\n'
        '  /* block comment */\n  "config": {"MD013": {"line_length": '
        "80}}\n}\n"
    )

    parsed = json.loads(_strip_json_comments(text))

    assert parsed["ignores"] == ["memories/**"], "the comment must not survive"


def test_a_comment_marker_inside_a_string_is_preserved() -> None:
    """``//`` inside a JSON string is data, not a comment."""
    text = '{"ignores": ["https://example.test/**"]}'

    parsed = json.loads(_strip_json_comments(text))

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
    assert _is_ignored(relative, _ignores(REPOSITORY_ROOT)) is True, (
        f"{relative} must be excluded by the Markdownlint ignores"
    )


@pytest.mark.parametrize(
    "relative",
    ["docs/developers-guide.md", "docs/lading-design.md", "README.md"],
)
def test_ordinary_markdown_is_not_excluded(relative: str) -> None:
    """A guide is linted, so the detector must read it."""
    assert _is_ignored(relative, _ignores(REPOSITORY_ROOT)) is False, (
        f"{relative} is linted and must not be excluded"
    )


@_SKIP_OUTSIDE_WORKTREE
def test_the_discovered_markdown_set_is_not_empty() -> None:
    """An empty discovery would make the repository-wide check vacuous."""
    paths = _discovered(REPOSITORY_ROOT)

    assert paths, "Git discovered no Markdown, so the contract proves nothing"
    assert "docs/developers-guide.md" in paths, (
        "the developer guide must be in the discovered set"
    )


@_SKIP_OUTSIDE_WORKTREE
def test_the_repository_markdown_has_no_digit_led_heading_defects() -> None:
    """No tracked or non-ignored Markdown carries the manufactured-heading shape."""
    violations = _scan(
        REPOSITORY_ROOT,
        _discovered(REPOSITORY_ROOT),
        _ignores(REPOSITORY_ROOT),
    )

    assert not violations, (
        "Markdown contains digit-led headings that read as ATX headings:\n"
        + "\n".join(violations)
    )


@_SKIP_OUTSIDE_WORKTREE
def test_an_injected_defect_in_a_temporary_repository_is_reported(
    tmp_path: Path,
) -> None:
    """The scanner fails on a real repository carrying the shape.

    This is the negative control for the repository-wide check: the same code
    path, over a repository whose only difference is the offending line.
    """
    _git(tmp_path, "init")
    (tmp_path / MARKDOWNLINT_CONFIG).write_text('{"ignores": []}\n', encoding="utf-8")
    (tmp_path / "doc.md").write_text(
        "# Document\n\nProse about the cache (issue\n# 252)). Tail.\n",
        encoding="utf-8",
    )
    _git(tmp_path, "add", "doc.md")

    violations = _scan(
        tmp_path,
        _discovered(tmp_path),
        _ignores(tmp_path),
    )

    assert len(violations) == 1, violations
    assert violations[0].startswith("doc.md:4: # 252)). Tail."), violations[0]
