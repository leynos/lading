"""Line splitting and newline normalization shared by bump preparation.

Documentation reads keep raw CRLF and lone-CR sequences for the preview, while
the rewrite and the restore comparison work on LF text. This module owns that
single conversion so both stages agree.

:func:`source_lines` also lives here because two independent consumers need the
same line model: the fence renderer, which must align MarkdownIt token maps with
the source text, and the previous-version advisory, which reports line numbers a
reader will see in that same text. Owning it once keeps the two from drifting.
"""

import re
import typing as typ

__all__ = ["normalize_newlines", "source_lines"]

_SOURCE_LINE: typ.Final[re.Pattern[str]] = re.compile(
    r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$"
)


def normalize_newlines(text: str) -> str:
    """Return ``text`` with CRLF and lone CR sequences replaced by LF.

    Parameters
    ----------
    text : str
        Text whose line endings may mix CRLF, CR, and LF.

    Returns
    -------
    str
        The text with every CRLF and lone CR replaced by LF.
    """
    return text.replace("\r\n", "\n").replace("\r", "\n")


def source_lines(markdown_text: str) -> list[str]:
    """Split ``markdown_text`` on CR, LF, and CRLF only.

    ``str.splitlines`` also splits on U+2028 and other separators that
    MarkdownIt does not treat as line breaks, which would misalign token maps
    and reported line numbers.

    Parameters
    ----------
    markdown_text : str
        Text to split.

    Returns
    -------
    list[str]
        The source lines, each retaining its own ending.
    """
    return _SOURCE_LINE.findall(markdown_text)
