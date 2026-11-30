"""Lossless shell tokenization for the Cargo command documentation pass.

A command fence is edited by replacing source spans, never by re-serialising
parsed words. :func:`tokenize_shell` therefore records each token's exact
source offsets and whether an edit may touch its value: only a bare token or a
token wrapped in one matching quote pair is editable, and a backslash marks a
token unsafe. :func:`logical_commands` then groups tokens into the commands a
shell would run, honouring line continuations, comments, and the control
operators ``&&``, ``||``, ``;`` and ``|``.
"""

import collections.abc as cabc
import dataclasses as dc
import re
import typing as typ

__all__ = [
    "REDIRECTION_OPERATORS",
    "ShellToken",
    "logical_commands",
    "tokenize_shell",
]

_COMMAND_SEPARATORS: typ.Final[frozenset[str]] = frozenset({"&&", "&", "||", ";", "|"})
_MIN_QUOTED_LENGTH: typ.Final[int] = 2
_LINE_BREAK: typ.Final[re.Pattern[str]] = re.compile(r"\r\n|\r|\n")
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
            tokens.append(_plain_token(content[index:end], index))
            index = end
            continue
        redirection = _redirection_at(content, index)
        if redirection is not None:
            tokens.append(_plain_token(redirection, index))
            index += len(redirection)
            continue
        operator = _operator_at(content, index)
        if operator is not None:
            tokens.append(_plain_token(operator, index))
            index += len(operator)
            continue
        end = _scan_word(content, index)
        has_backslash = "\\" in content[index:end]
        tokens.append(_make_token(content, index, end, has_backslash=has_backslash))
        index = end
    return tokens


def logical_commands(
    content: str, tokens: cabc.Sequence[ShellToken]
) -> list[list[ShellToken]]:
    """Return the commands a shell would run for ``tokens``.

    Parameters
    ----------
    content : str
        The fence text that produced ``tokens``.
    tokens : cabc.Sequence[ShellToken]
        Tokens in source order.

    Returns
    -------
    list[list[ShellToken]]
        One token list per logical command. Line continuations join lines,
        comments are dropped, and control operators split commands.
    """
    return [
        command
        for line in _logical_lines(content, tokens)
        for command in _separator_groups(line)
    ]


def _scan_comment(content: str, start: int) -> int:
    """Return the offset of the line break ending the comment, or the end."""
    index = start
    while index < len(content) and content[index] not in "\r\n":
        index += 1
    return index


def _plain_token(text: str, start: int) -> ShellToken:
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


@dc.dataclass(slots=True)
class _LineState:
    """Track continuation and comment state while grouping lines."""

    continued: bool = False
    joined_prefix: str | None = None
    joined_start: int = 0
    gap_start: int = 0
    in_comment: bool = False


def _logical_lines(
    content: str, tokens: cabc.Sequence[ShellToken]
) -> list[list[ShellToken]]:
    """Group tokens into lines, honouring continuations and comments."""
    lines: list[list[ShellToken]] = []
    current: list[ShellToken] = []
    state = _LineState()
    previous_end = 0
    for token in tokens:
        state.gap_start = previous_end
        breaks = _line_break_count(content, state.gap_start, token.start)
        previous_end = token.end
        if breaks:
            current = _begin_line(state, lines, current, breaks)
        token = _apply_continuation(token, state, current, content)
        if _consume_line_token(token, state):
            continue
        current.append(token)
    _flush_pending(state, current)
    lines.append(current)
    return [line for line in lines if line]


def _apply_continuation(
    token: ShellToken,
    state: _LineState,
    current: list[ShellToken],
    content: str,
) -> ShellToken:
    """Join or flush a pending continued word before ``token``."""
    prefix = state.joined_prefix
    state.joined_prefix = None
    if prefix is None:
        return token
    if _should_join(content, state.gap_start, token):
        return _joined_token(token, prefix, state.joined_start)
    current.append(_plain_token(prefix, state.joined_start))
    return token


def _flush_pending(state: _LineState, current: list[ShellToken]) -> None:
    """Append a pending continued word before the final command is closed."""
    if state.joined_prefix is not None:
        current.append(_plain_token(state.joined_prefix, state.joined_start))
        state.joined_prefix = None


def _should_join(content: str, gap_start: int, token: ShellToken) -> bool:
    """Return whether a continued word joins ``token``."""
    return _fragments_are_adjacent(content, gap_start, token.start) and (
        not _is_operator_token(token)
    )


def _is_operator_token(token: ShellToken) -> bool:
    """Return whether ``token`` is a control or redirection operator."""
    return token.text in _COMMAND_SEPARATORS or token.text in REDIRECTION_OPERATORS


def _begin_line(
    state: _LineState,
    lines: list[list[ShellToken]],
    current: list[ShellToken],
    breaks: int,
) -> list[ShellToken]:
    """Close the previous logical line unless one break was continued."""
    joined = state.continued and breaks == 1
    if not joined:
        if state.joined_prefix is not None:
            current.append(_plain_token(state.joined_prefix, state.joined_start))
        if current:
            lines.append(current)
            current = []
        state.joined_prefix = None
    state.continued = False
    state.in_comment = False
    return current


def _consume_line_token(token: ShellToken, state: _LineState) -> bool:
    """Update line state for a token that is not command content."""
    if state.in_comment:
        return True
    if token.text.startswith("#"):
        state.in_comment = True
        return True
    if _ends_with_continuation(token):
        state.continued = True
        if token.text != "\\":
            state.joined_prefix = token.text[:-1]
            state.joined_start = token.start
        return True
    return False


def _ends_with_continuation(token: ShellToken) -> bool:
    """Return whether ``token`` ends with an unescaped continuation backslash."""
    trailing = len(token.text) - len(token.text.rstrip("\\"))
    return trailing % 2 == 1


def _joined_token(token: ShellToken, prefix: str, start: int) -> ShellToken:
    """Return a non-editable token joining a continued word to ``token``."""
    joined = _plain_token(f"{prefix}{token.text}", start)
    return dc.replace(joined, end=token.end, value_end=token.end)


def _line_break_count(content: str, start: int, end: int) -> int:
    """Return the number of physical line breaks in ``content[start:end]``."""
    return len(_LINE_BREAK.findall(content[start:end]))


def _fragments_are_adjacent(content: str, start: int, end: int) -> bool:
    """Return whether the continued fragments have no whitespace between them."""
    after_break = _LINE_BREAK.split(content[start:end])[-1]
    return not after_break


def _separator_groups(tokens: cabc.Sequence[ShellToken]) -> list[list[ShellToken]]:
    """Split one line at unquoted command-control separators."""
    groups: list[list[ShellToken]] = []
    current: list[ShellToken] = []
    for token in tokens:
        if token.text in _COMMAND_SEPARATORS:
            if current:
                groups.append(current)
                current = []
            continue
        current.append(token)
    if current:
        groups.append(current)
    return groups
