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

:func:`discovered_markdown` supplies the file set the linter reads: tracked and
non-ignored untracked Markdown, minus the ``ignores`` in
``.markdownlint-cli2.jsonc``, which :func:`ignores` and :func:`is_ignored`
apply.

Only HTML comments are recognised among HTML blocks. The other CommonMark HTML
block forms (``<div>`` and friends) can also hide a ``#`` from the linter, but
they are rare in prose and none appears in this repository; a file that gains
one can extend this scanner rather than have the contract fail on it.
"""

import collections.abc as cabc
import json
import re
import shutil
import subprocess
import typing as typ
from pathlib import Path, PurePosixPath

from tests.helpers.markdown_fence_scan import (
    list_context,
    quote_depth,
    strip_quotes,
    unmarked_fence_end,
)

__all__ = [
    "MARKDOWNLINT_CONFIG",
    "discovered_markdown",
    "ignores",
    "is_ignored",
    "numbered_section_violations",
    "scan_markdown",
    "strip_json_comments",
]

MARKDOWNLINT_CONFIG = ".markdownlint-cli2.jsonc"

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


def _git_binary() -> str:
    """Return Git's path, refusing to scan a set it cannot enumerate.

    Returns
    -------
    str
        The resolved executable.

    Raises
    ------
    RuntimeError
        If Git is not installed.
    """
    found = shutil.which("git")
    if found is None:
        message = "git executable not found on PATH"
        raise RuntimeError(message)
    return found


def strip_json_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments that sit outside JSON strings.

    Returns
    -------
    str
        The text with comments removed, ready for :mod:`json`.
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


def ignores(root: Path) -> tuple[str, ...]:
    """Return the ``ignores`` globs from the Markdownlint configuration.

    Returns
    -------
    tuple[str, ...]
        The ignore patterns, in configuration order.

    Raises
    ------
    TypeError
        If ``ignores`` is present but is not a JSON array, which means the
        configuration shape changed and the contract can no longer trust it.
    """
    text = (root / MARKDOWNLINT_CONFIG).read_text(encoding="utf-8")
    configuration = typ.cast("dict[str, object]", json.loads(strip_json_comments(text)))
    patterns = configuration.get("ignores", [])
    if not isinstance(patterns, list):
        message = f"{MARKDOWNLINT_CONFIG}: ignores must be a JSON array"
        raise TypeError(message)
    return tuple(typ.cast("list[str]", patterns))


def is_ignored(relative: str, patterns: cabc.Sequence[str]) -> bool:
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


def discovered_markdown(root: Path) -> list[str]:
    """Return the Markdown files ``markdownlint-cli2`` would lint, sorted.

    Git supplies the set: tracked files plus untracked files it does not
    ignore, which is the same population ``make check-fmt`` formats. A tracked
    path whose deletion is not yet staged is still in Git's index but has no
    file to read, so it is dropped here rather than failing the scan; a path
    that exists but cannot be read still reaches the read and fails there.

    Returns
    -------
    list[str]
        Repository-relative POSIX paths.
    """
    git = _git_binary()
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [
            git,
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
    return sorted(
        name
        for name in completed.stdout.split("\0")
        if name and _is_present(root / name)
    )


def _is_present(path: Path) -> bool:
    """Return whether ``path`` is there to read, keeping dangling symlinks."""
    return path.exists() or path.is_symlink()


def _is_numbered_section(text: str) -> bool:
    """Return whether ``text`` has one of the repository's numbered shapes."""
    return any(shape.match(text) for shape in _SECTION_SHAPES)


def _comment_after(content: str, *, in_comment: bool) -> bool:
    """Return the HTML-comment state after ``content``, given the state before.

    CommonMark lets an HTML comment hide a ``#`` from the linter, so a
    commented-out heading is not the defect this module rejects. Comment
    openers are recognised only at the start of the content, which is where
    CommonMark allows them; a marker after prose is literal text.

    Returns
    -------
    bool
        Whether the comment is still open after this line.
    """
    if in_comment:
        return _COMMENT_CLOSE not in content
    opener = _COMMENT_OPEN.match(content)
    if opener is None:
        return False
    return _COMMENT_CLOSE not in content[opener.end() :]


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


def numbered_section_violations(lines: cabc.Sequence[str]) -> list[Violation]:
    """Return the digit-led headings in ``lines`` that must not exist.

    A candidate is reported when it follows non-blank text, or when its text
    does not match a numbered-section shape. The first line counts as following
    a blank line, as MD022 assumes. Fenced code and HTML comments are skipped:
    a heading inside either is not what the renderer sees.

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
    in_comment = False
    index = 0
    while index < len(lines):
        raw = lines[index]
        depth = quote_depth(raw)
        list_indent = _container_indent(levels, depth, raw)
        fence_end = unmarked_fence_end(lines, index, list_indent)
        if fence_end is not None:
            index = fence_end
            continue
        content = strip_quotes(raw, depth) or ""
        in_comment = _comment_after(content, in_comment=in_comment)
        if not in_comment:
            match = _CANDIDATE.match(content)
            if match is not None:
                follows_prose = index > 0 and bool(lines[index - 1].strip())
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
