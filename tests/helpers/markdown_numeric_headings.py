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

Only HTML comments are recognized among HTML blocks. The other CommonMark HTML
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
    strip_list_items,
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

#: Sections ending a number run with ``.`` or ``:``: ``1. Overview``,
#: ``4a. Title``, ``1.2. Step``, ``7.6.5. Caller``, ``0.1: text``. The leading
#: number is capped at two digits so a wrapped ``252.`` cannot pass as one.
_DOT_OR_COLON = re.compile(r"^\d{1,2}[A-Za-z]?(?:[.-]\d+[A-Za-z]?)*[.:][ \t]+\S")
#: Sections ending in ``)``: ``1) Design``, ``11) References``. A wrapped issue
#: reference is the reason this needs care: ``55) and more`` is prose that the
#: formatter wrapped out of a sentence, not a section, so the ``)`` form must be
#: followed by a heading-like word. This repository titles sections in sentence
#: case, and a following capital, digit, or code span is the observable signal;
#: ``252)`` never qualifies, having too many digits, and ``55) and`` fails the
#: capital test.
_PAREN_SECTION = re.compile(r"^\d{1,2}\)[ \t]+(?:[A-Z`]|\d)")
#: Unpunctuated dotted headings: ``7.1 A bounded policy``,
#: ``5.2-5.4 Adopt the abstraction``.
_DOTTED_SECTION = re.compile(r"^\d{1,2}(?:[.-]\d+)+[ \t]+\S")
#: Dated addendum headings used by the architectural decision records:
#: ``2026-11-22: Issue #256 artefact layout``.
_DATED_SECTION = re.compile(r"^\d{4}-\d{2}-\d{2}[.:]?[ \t]+\S")

_SECTION_SHAPES = (
    _DOT_OR_COLON,
    _PAREN_SECTION,
    _DOTTED_SECTION,
    _DATED_SECTION,
)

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
    recognized only at the start of the content, which is where CommonMark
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


@dc.dataclass(slots=True)
class _CommentState:
    """The open HTML comment, if any, and the list item that owns it.

    A comment is owned by a quote depth and the content column of the list item
    it opened in (``0`` outside any list). It ends when its closing delimiter
    is read, when a new list item opens at or outdented from that column, or
    when the quote depth drops below the owner's.
    """

    depth: int = 0
    item_column: int = 0
    is_open: bool = False


def _opens_item(content: str, container: int) -> bool:
    """Return whether ``content`` starts a new list item."""
    return bool(strip_list_items(content, container)[1])


def _leaves_owner(
    state: _CommentState, depth: int, item_column: int, content: str
) -> bool:
    """Return whether the line sits outside the item that owns the comment.

    A shallower quote, an outdent below the owner's column, or a new item at
    the owner's column all end the item the comment lived in, and with it the
    HTML block.

    Returns
    -------
    bool
        Whether the comment's owning item has ended.
    """
    if depth < state.depth or item_column < state.item_column:
        return True
    return item_column == state.item_column and _opens_item(content, item_column)


def _advance_comment(
    state: _CommentState,
    depth: int,
    item_column: int,
    content: str,
) -> bool:
    """Update ``state`` for one line and say whether to skip the line.

    Returns
    -------
    bool
        ``True`` when the line is comment content, including the line carrying
        the closing delimiter; ``False`` when it is outside the comment and
        must be read as Markdown.
    """
    if not state.is_open:
        return False
    if _leaves_owner(state, depth, item_column, content):
        state.is_open = False
        return False
    state.is_open = _COMMENT_CLOSE not in content
    return True


def _open_comment(
    state: _CommentState, depth: int, item_column: int, content: str
) -> None:
    """Open a comment when ``content`` (list markers already stripped) starts one."""
    if _opens_comment(content):
        state.depth = depth
        state.item_column = item_column
        state.is_open = True


@dc.dataclass(slots=True)
class _Cursor:
    """What one scan has seen so far: the open list levels and comment."""

    levels: _ListLevels = dc.field(default_factory=dict)
    comment: _CommentState = dc.field(default_factory=_CommentState)


def _pending_indent(cursor: _Cursor, depth: int, raw: str) -> int:
    """Return the enclosing list column for ``raw`` without changing state.

    Returns
    -------
    int
        The content column of the enclosing list item, or ``0``.
    """
    return list_context(raw, list(cursor.levels.get(depth, [])))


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
        item_column = _pending_indent(cursor, depth, raw)
        if _advance_comment(cursor.comment, depth, item_column, content):
            index += 1
            continue
        fence_end = unmarked_fence_end(lines, index, item_column)
        if fence_end is not None:
            # Commit the opener's list item so lines after the fence are read
            # relative to it, then resume past the fence body.
            _container_indent(cursor.levels, depth, raw)
            index = fence_end
            continue
        indent = _container_indent(cursor.levels, depth, raw)
        # A comment may open on the list marker's own line (``- <!--``) or on
        # an indented line of the item (``    <!--``), so dedent to the item
        # and then strip any marker still in front of the opener.
        opener_text = strip_list_items(dedent(content, indent), 0)[0]
        _open_comment(cursor.comment, depth, indent, opener_text)
        # The heading text is the line dedented to its container; a marker
        # that shares the line (``- # 252)``) is not a wrapped reference, so
        # ``_CANDIDATE`` rejects the leftover marker rather than matching it.
        match = _CANDIDATE.match(dedent(content, indent))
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
