r"""The ``lading: no-bump`` marker and the lines it protects.

A TOML fence is protected from rewriting when the marker appears in the
contiguous run of comment-only ``html_block`` tokens directly before it at the
fence's own nesting level. The same marker may also acknowledge a single
historical mention on the line that carries it.

This module owns the marker's spelling, the association rules, and the query
that reports which source lines a reader has acknowledged. The fence renderer in
:mod:`lading.commands.bump_docs_markdown` and the previous-version advisory in
:mod:`lading.commands.bump_docs_references` both consume it, so the rules are
defined once.

Examples
--------
>>> from lading.commands.bump_docs_markers import exempt_line_numbers
>>> text = "<!-- lading: no-bump --> Kept at v1.0.0.\nStill tracked v1.0.0.\n"
>>> sorted(exempt_line_numbers(text))
[0]
"""

import collections.abc as cabc
import re
import typing as typ

from markdown_it import MarkdownIt

from lading.utils.text import source_lines

if typ.TYPE_CHECKING:  # pragma: no cover - typing helpers only
    from markdown_it.token import Token

__all__ = [
    "NO_BUMP_MARKER",
    "contains_no_bump_marker",
    "exempt_line_numbers",
    "is_fence_protected",
]

NO_BUMP_MARKER: typ.Final[str] = "<!-- lading: no-bump -->"
_NO_BUMP_MARKER_PATTERN: typ.Final[re.Pattern[str]] = re.compile(
    r"<!--\s*lading:\s*no-bump\s*-->"
)
_HTML_COMMENT_BLOCK: typ.Final[re.Pattern[str]] = re.compile(
    r"\s*(?:<!--(?:(?!-->).)*-->\s*)*", re.DOTALL
)


def contains_no_bump_marker(text: str) -> bool:
    """Return whether ``text`` contains the opt-out marker.

    Parameters
    ----------
    text
        Text to inspect, typically one source line or an HTML comment block.

    Returns
    -------
    bool
        ``True`` when the marker appears in ``text``.

    Examples
    --------
    >>> contains_no_bump_marker("<!-- lading: no-bump -->")
    True
    >>> contains_no_bump_marker("<!-- lading: bump -->")
    False
    """
    return _NO_BUMP_MARKER_PATTERN.search(text) is not None


def is_fence_protected(tokens: cabc.Sequence[Token], fence_index: int) -> bool:
    """Return whether the fence at ``fence_index`` carries the opt-out marker.

    The marker is associated through the contiguous run of comment-only
    ``html_block`` tokens directly before the fence at the fence's own nesting
    level. The run ends at any other token type or level, at a non-comment HTML
    block, or at a container boundary, so prose, a heading, other HTML, another
    fence, and a list or block-quote edge all break the association. A marker
    written inside a fence body is fence content, not an ``html_block`` token.

    Parameters
    ----------
    tokens
        The complete token stream for one Markdown document.
    fence_index
        Index of the fence token to inspect.

    Returns
    -------
    bool
        ``True`` when the marker protects the fence.
    """
    level = tokens[fence_index].level
    index = fence_index - 1
    while index >= 0:
        token = tokens[index]
        if token.type != "html_block" or token.level != level:
            return False
        if _HTML_COMMENT_BLOCK.fullmatch(token.content) is None:
            return False
        if contains_no_bump_marker(token.content):
            return True
        index -= 1
    return False


def exempt_line_numbers(markdown_text: str) -> frozenset[int]:
    r"""Return the 0-based line indices a reader has acknowledged.

    A line is exempt when it carries the marker itself, or when it lies inside a
    fence whose pre-fence comment run carries it. The fence protection uses the
    same association as the rewrite, so a fence the documentation pass leaves
    untouched is also a fence the advisory leaves unreported.

    Parameters
    ----------
    markdown_text
        The complete Markdown document.

    Returns
    -------
    frozenset[int]
        0-based line indices, matching :func:`source_lines` indices.

    Examples
    --------
    >>> text = "<!-- lading: no-bump -->\n```toml\nversion = \"1.0.0\"\n```\n"
    >>> sorted(exempt_line_numbers(text))
    [0, 1, 2, 3]
    """
    lines = source_lines(markdown_text)
    exempt = {
        index for index, line in enumerate(lines) if contains_no_bump_marker(line)
    }
    tokens = MarkdownIt("commonmark").parse(markdown_text)
    for index, token in enumerate(tokens):
        if token.type != "fence" or token.map is None:
            continue
        if is_fence_protected(tokens, index):
            start, end = token.map
            exempt.update(range(start, end))
    return frozenset(exempt)
