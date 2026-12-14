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


type _Comment = tuple[int, bool]


def _comment_state(
    state: _Comment,
    depth: int,
    content: str,
) -> _Comment:
    """Return the comment state after one line, given the state before it.

    An HTML block ends with its containing block, so a comment opened inside a
    block quote ends when the quote does, even with no ``-->``. An unclosed
    top-level comment runs to the end of the document.

    Returns
    -------
    _Comment
        The quote depth that owns any open comment, and whether one is open
        after this line.
    """
    depth_open, is_open = state
    if is_open and depth < depth_open:
        is_open = False
    if not is_open:
        return (depth, True) if _opens_comment(content) else (depth_open, False)
    return (depth_open, _inside_comment(content))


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
    levels: _ListLevels = {}
    comment: _Comment = (0, False)
    index = 0
    while index < len(lines):
        raw = lines[index]
        depth = quote_depth(raw)
        content = strip_quotes(raw, depth) or ""
        was_open = comment[1]
        comment = _comment_state(comment, depth, content)
        if was_open or comment[1]:
            index += 1
            continue
        list_indent = _container_indent(levels, depth, raw)
        fence_end = unmarked_fence_end(lines, index, list_indent)
        if fence_end is not None:
            index = fence_end
            continue
        match = _CANDIDATE.match(dedent(content, list_indent))
        if match is not None:
            follows_prose = index > 0 and not _is_blank(lines[index - 1])
            if follows_prose or not _is_numbered_section(match.group("text")):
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
