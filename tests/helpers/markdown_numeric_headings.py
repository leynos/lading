"""Detect digit-led ATX headings that a formatter can manufacture.

``make fmt`` runs ``mdtablefix --wrap`` before ``markdownlint-cli2 --fix``.
When a prose paragraph carries a bare issue reference such as ``(issue #252)``
and the wrap falls immediately before the ``#``, the next line begins with
``#252``. The linter reads that as an ATX heading with a missing space, and its
``MD018`` autofix rewrites it to ``# 252)``: a real heading that changes the
paragraph's meaning for every renderer.

:func:`numbered_section_violations` reports that shape. A digit-led heading is
accepted only when it follows a blank line and matches one of the repository's
numbered-section forms, such as ``1. Overview``, ``4a. Title``, ``1.2. Step``,
or the dated ``2026-11-22:`` addendum form. Fenced code and HTML comments are
skipped, because neither can produce an ATX heading.

:func:`scan_markdown` applies the detector to a file set that
``tests/helpers/markdown_headings_files.py`` supplies, which is the population
``markdownlint-cli2`` lints.

Only HTML comments are recognised among HTML blocks. The other CommonMark HTML
block forms (``<div>`` and friends) can also hide a ``#`` from the linter, but
they are rare in prose and none appears in this repository; a file that gains
one can extend this scanner rather than have the contract fail on it.

Only a line whose own content is digit-led is a candidate. A heading sharing a
line with a list marker, such as ``- # 252) foo``, is therefore not reported:
the formatter never manufactures that shape from prose, because a wrapped list
item continues on an indented line, which this module does examine.
"""

import collections.abc as cabc
import dataclasses as dc
import re
from pathlib import Path

from tests.helpers.markdown_fence_scan import (
    dedent,
    list_context,
    quote_depth,
    strip_quotes,
    unmarked_fence_end,
)
from tests.helpers.markdown_headings_files import is_ignored

__all__ = ["numbered_section_violations", "scan_markdown"]

#: A digit-led ATX heading, with at most three leading spaces as CommonMark
#: allows. The captured text starts with a digit, which is what makes the line
#: a candidate rather than an ordinary heading.
_CANDIDATE = re.compile(r"^ {0,3}#{1,6}[ \t]+(?P<text>\d.*)$")

#: An HTML comment block opener. CommonMark requires the marker to start the
#: line, within the same three-space allowance as a heading.
_COMMENT_OPEN = re.compile(r"^ {0,3}<!--")
_COMMENT_CLOSE = "-->"

#: Numbered section headings that end a number run with punctuation:
#: ``1. Overview``, ``4a. Title``, ``1.2. Step``, ``7.6.5. Caller``,
#: ``1) Design``, ``0.1: text``. The leading number is capped at two digits so
#: a wrapped issue number such as ``252)`` cannot pass as a section number.
_TERMINATED_SECTION = re.compile(r"^\d{1,2}[A-Za-z]?(?:[.-]\d+[A-Za-z]?)*[.):][ \t]+\S")
#: Unpunctuated dotted headings: ``7.1 A bounded policy``,
#: ``5.2-5.4 Adopt the abstraction``.
_DOTTED_SECTION = re.compile(r"^\d{1,2}(?:[.-]\d+)+[ \t]+\S")
#: Dated addendum headings used by the architectural decision records:
#: ``2026-11-22: Issue #256 artefact layout``.
_DATED_SECTION = re.compile(r"^\d{4}-\d{2}-\d{2}[.:]?[ \t]+\S")

_SECTION_SHAPES = (_TERMINATED_SECTION, _DOTTED_SECTION, _DATED_SECTION)

#: Why a violation is reported, quoted in every message.
HINT = (
    "a line beginning '# ' plus digits is read as an ATX heading; write the "
    "reference as a link, such as "
    "[#252](https://github.com/leynos/lading/issues/252), or keep the number "
    "away from the start of a wrapped line"
)

type Violation = tuple[int, str]


def _is_numbered_section(text: str) -> bool:
    """Return whether ``text`` has one of the repository's numbered shapes."""
    return any(shape.match(text) for shape in _SECTION_SHAPES)


def _opens_comment(content: str) -> bool:
    """Return whether ``content`` opens an HTML comment it does not also close.

    CommonMark lets an HTML comment hide a ``#`` from the linter, so a
    commented-out heading is not the defect this module rejects. An opener is
    recognised only at the start of the content, which is where CommonMark
    allows one; a marker after prose is literal text.

    Returns
    -------
    bool
        Whether the comment is still open after this line.
    """
    opener = _COMMENT_OPEN.match(content)
    if opener is None:
        return False
    return _COMMENT_CLOSE not in content[opener.end() :]


def _inside_comment(content: str) -> bool:
    """Return whether ``content`` leaves an already-open comment open."""
    return _COMMENT_CLOSE not in content


def _is_blank(raw: str) -> bool:
    """Return whether ``raw`` is blank once its block-quote markers are gone.

    A bare ``>`` continues a block quote without adding a line of content, so
    MD022 treats it as the blank line above a heading. A line that still
    carries prose, with or without a marker, is not blank.

    Returns
    -------
    bool
        Whether the line contributes no content of its own.
    """
    content = strip_quotes(raw, quote_depth(raw)) or ""
    return not content.strip()


type _ListLevels = dict[int, list[int]]


def _container_indent(levels: _ListLevels, depth: int, raw: str) -> int:
    """Return the enclosing list indentation for ``raw`` at ``depth``.

    List levels are scoped to a block-quote depth, so levels deeper than the
    current quote are discarded rather than inherited by a later quote.

    Returns
    -------
    int
        The content indentation of the enclosing list item, or ``0``.
    """
    for stale in [key for key in levels if key > depth]:
        del levels[stale]
    return list_context(raw, levels.setdefault(depth, []))


@dc.dataclass(frozen=True, slots=True)
class _Container:
    """Where a line sits, as a key two lines can be compared on.

    ``prefix`` encodes the block-quote markers and the list-item indentation,
    the two things that define a container. Two lines with the same prefix are
    in the same container, which is what decides whether an HTML comment
    opened on one still covers the other.
    """

    prefix: str


def _container(depth: int, list_indent: int) -> _Container:
    """Return the container key for a line at ``depth`` and ``list_indent``.

    Returns
    -------
    _Container
        The immutable container key.
    """
    return _Container(f"{'>' * depth}/{list_indent}")


@dc.dataclass(slots=True)
class _CommentState:
    """The open HTML comment, if any, and the container that owns it."""

    owner: _Container | None = None


def _comment_after(state: _CommentState, container: _Container, content: str) -> bool:
    """Update ``state`` for one line and return whether it lies in a comment.

    An HTML block ends with its containing block, so a comment opened in one
    container does not outlive it. A line in a different container therefore
    starts clean, and is examined rather than skipped. An unclosed comment in
    the document's own container runs to the end.

    Returns
    -------
    bool
        Whether the line is comment content and must not be read as Markdown.
    """
    if state.owner is not None and state.owner != container:
        state.owner = None
    if state.owner is not None:
        if _COMMENT_CLOSE in content:
            state.owner = None
        return True
    if _opens_comment(content):
        state.owner = container
        return True
    return False


@dc.dataclass(slots=True)
class _Cursor:
    """What one scan has seen so far: the open list levels and comment."""

    levels: _ListLevels = dc.field(default_factory=dict)
    comment: _CommentState = dc.field(default_factory=_CommentState)


def _hidden_end(
    lines: cabc.Sequence[str],
    index: int,
    list_indent: int,
    cursor: _Cursor,
) -> int | None:
    """Return where a fence or comment starting at ``index`` ends, if any.

    The comment is updated for this line before the fence is looked for, so
    backticks inside a comment are comment content rather than a fence opener,
    and a line that leaves the comment's container is examined rather than
    skipped.

    Returns
    -------
    int | None
        The index to resume at after hidden content, or ``None`` when the line
        at ``index`` is ordinary Markdown.
    """
    raw = lines[index]
    depth = quote_depth(raw)
    content = strip_quotes(raw, depth) or ""
    container = _container(depth, list_indent)
    if _comment_after(cursor.comment, container, dedent(content, list_indent)):
        return index + 1
    return unmarked_fence_end(lines, index, list_indent)


def _is_violation(lines: cabc.Sequence[str], index: int, text: str) -> bool:
    """Return whether the digit-led heading at ``index`` must not exist."""
    follows_prose = index > 0 and not _is_blank(lines[index - 1])
    return follows_prose or not _is_numbered_section(text)


def numbered_section_violations(lines: cabc.Sequence[str]) -> list[Violation]:
    """Return the digit-led headings in ``lines`` that must not exist.

    A candidate is reported when it follows non-blank text, or when its text
    does not match a numbered-section shape. The first line counts as following
    a blank line, as MD022 assumes. Fenced code and HTML comments are skipped:
    a heading inside either is not what the renderer sees, and backticks inside
    a comment are comment content rather than a fence.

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
    cursor = _Cursor()
    index = 0
    while index < len(lines):
        raw = lines[index]
        depth = quote_depth(raw)
        content = strip_quotes(raw, depth) or ""
        list_indent = _container_indent(cursor.levels, depth, raw)
        resume = _hidden_end(lines, index, list_indent, cursor)
        if resume is not None:
            index = resume
            continue
        match = _CANDIDATE.match(dedent(content, list_indent))
        if match is not None and _is_violation(lines, index, match.group("text")):
            found.append((index + 1, raw.strip()))
        index += 1
    return found


def _messages(relative: str, found: cabc.Iterable[Violation]) -> list[str]:
    """Render one file's violations as ``path:line: text`` messages."""
    return [
        f"{relative}:{line_number}: {text} -- {HINT}" for line_number, text in found
    ]


def scan_markdown(
    root: Path,
    paths: cabc.Iterable[str],
    patterns: cabc.Sequence[str],
) -> list[str]:
    """Return every violation message across ``paths``, ignoring ``patterns``.

    Parameters
    ----------
    root : Path
        The repository root the paths are relative to.
    paths : collections.abc.Iterable[str]
        Repository-relative POSIX paths to scan.
    patterns : collections.abc.Sequence[str]
        Globs to skip, as ``tests.helpers.markdown_headings_files.ignores``
        returns them.

    Returns
    -------
    list[str]
        One message per violation, in discovery order.
    """
    messages: list[str] = []
    for relative in paths:
        if is_ignored(relative, patterns):
            continue
        lines = (root / relative).read_text(encoding="utf-8").splitlines()
        messages.extend(_messages(relative, numbered_section_violations(lines)))
    return messages
