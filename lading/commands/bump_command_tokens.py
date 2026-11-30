"""Lossless shell tokenization for the Cargo command documentation pass.

A command fence is edited by replacing source spans, never by re-serialising
parsed words. :func:`tokenize_shell` therefore records each token's exact
source offsets and whether an edit may touch its value: only a bare token or a
token wrapped in one matching quote pair is editable, and a backslash marks a
token unsafe. Command grouping lives in
:mod:`lading.commands.bump_command_grouping`.
"""

import dataclasses as dc
import typing as typ

__all__ = [
    "REDIRECTION_OPERATORS",
    "ShellToken",
    "plain_token",
    "tokenize_shell",
]

_MIN_QUOTED_LENGTH: typ.Final[int] = 2
REDIRECTION_OPERATORS: typ.Final[tuple[str, ...]] = (
    "&>>",
    "&>",
    ">>",
    "<<-",
    "<<",
    ">&",
    "<&",
    ">",
    "<",
)


@dc.dataclass(frozen=True, slots=True)
class ShellToken:
    """One shell token and the source span of its unquoted value.

    Attributes
    ----------
    text : str
        The raw source text, including any surrounding quotes.
    value : str
        The text without one complete surrounding quote pair, when editable.
    start : int
        Offset of the first source character.
    end : int
        Offset just past the last source character.
    value_start : int
        Offset of the first character an edit may replace.
    value_end : int
        Offset just past the last character an edit may replace.
    is_editable : bool
        Whether the token is bare or wrapped in one matching quote pair and
        contains no backslash escape.
    """

    text: str
    value: str
    start: int
    end: int
    value_start: int
    value_end: int
    is_editable: bool


def tokenize_shell(content: str) -> list[ShellToken]:
    """Split ``content`` into shell tokens without losing their spans.

    Parameters
    ----------
    content : str
        The fenced command text to tokenize.

    Returns
    -------
    list[ShellToken]
        Tokens in source order, with control operators as their own tokens.
    """
    tokens: list[ShellToken] = []
    index = 0
    while index < len(content):
        character = content[index]
        if character.isspace():
            index += 1
            continue
        if character == "#":
            end = _scan_comment(content, index)
            tokens.append(plain_token(content[index:end], index))
            index = end
            continue
        redirection = _redirection_at(content, index)
        if redirection is not None:
            tokens.append(plain_token(redirection, index))
            index += len(redirection)
            continue
        operator = _operator_at(content, index)
        if operator is not None:
            tokens.append(plain_token(operator, index))
            index += len(operator)
            continue
        end = _scan_word(content, index)
        has_backslash = "\\" in content[index:end]
        tokens.append(_make_token(content, index, end, has_backslash=has_backslash))
        index = end
    return tokens


def _scan_comment(content: str, start: int) -> int:
    """Return the offset of the line break ending the comment, or the end."""
    index = start
    while index < len(content) and content[index] not in "\r\n":
        index += 1
    return index


def plain_token(text: str, start: int) -> ShellToken:
    """Return a non-editable token for uninterpreted source text."""
    end = start + len(text)
    return ShellToken(
        text=text,
        value=text,
        start=start,
        end=end,
        value_start=start,
        value_end=end,
        is_editable=False,
    )


def _redirection_at(content: str, index: int) -> str | None:
    """Return the shell redirection operator starting at ``index``, if any."""
    for operator in REDIRECTION_OPERATORS:
        if content.startswith(operator, index):
            return operator
    return None


def _operator_at(content: str, index: int) -> str | None:
    """Return the shell control operator starting at ``index``, if any."""
    for operator in ("&&", "||"):
        if content.startswith(operator, index):
            return operator
    return content[index] if content[index] in "&;|" else None


def _scan_word(content: str, start: int) -> int:
    """Return the end of the word starting at ``start``.

    A quote protects whitespace and control operators. A backslash consumes
    the character that follows it, except when it precedes a line break, where
    the backslash ends the word so the caller can treat it as a continuation.

    Returns
    -------
    int
        Offset just past the word, or just past a trailing line-continuation
        backslash.
    """
    index = start
    quote: str | None = None
    while index < len(content):
        if quote is not None:
            index, quote = _scan_quoted(content, index, quote)
            continue
        character = content[index]
        if character in "'\"":
            quote = character
            index += 1
            continue
        if _is_word_boundary(content, index, character):
            break
        next_index = _scan_escaped(content, index)
        if next_index is None:
            return index + 1
        index = next_index
    return index


def _is_word_boundary(content: str, index: int, character: str) -> bool:
    """Return whether ``character`` ends the current shell word."""
    if character.isspace():
        return True
    return (
        _operator_at(content, index) is not None
        or _redirection_at(content, index) is not None
    )


def _scan_quoted(content: str, index: int, quote: str) -> tuple[int, str | None]:
    """Return the offset after one quoted character and the remaining quote."""
    character = content[index]
    if character == quote:
        return index + 1, None
    if character == "\\" and quote == '"':
        return index + 2, quote
    return index + 1, quote


def _scan_escaped(content: str, index: int) -> int | None:
    """Return the offset after an escape, or ``None`` for a continuation."""
    if content[index] != "\\":
        return index + 1
    if index + 1 < len(content) and content[index + 1] in "\r\n":
        return None
    return index + 2


def _is_quoted_token(text: str) -> bool:
    """Return whether ``text`` is wrapped in one matching quote pair."""
    return (
        len(text) >= _MIN_QUOTED_LENGTH
        and text[0] in "'\""
        and text[-1] == text[0]
        and text[0] not in text[1:-1]
    )


def _make_token(
    content: str, start: int, end: int, *, has_backslash: bool
) -> ShellToken:
    """Build a token, marking only safely editable spans as editable."""
    text = content[start:end]
    is_quoted = _is_quoted_token(text)
    is_bare = not any(character in "'\"" for character in text)
    is_editable = not has_backslash and (is_bare or is_quoted)
    value_start, value_end = (start + 1, end - 1) if is_quoted else (start, end)
    value = content[value_start:value_end] if is_editable else text
    return ShellToken(
        text=text,
        value=value,
        start=start,
        end=end,
        value_start=value_start,
        value_end=value_end,
        is_editable=is_editable,
    )
