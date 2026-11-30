"""Group shell tokens into the commands a shell would run.

:func:`logical_commands` applies line continuations, comments, blank lines, and
the control operators ``&&``, ``&``, ``||``, ``;`` and ``|`` to the tokens from
:mod:`lading.commands.bump_command_tokens`. It records no source spans of its
own; the tokenizer owns those.
"""

import collections.abc as cabc
import dataclasses as dc
import re
import typing as typ

from lading.commands.bump_command_tokens import (
    REDIRECTION_OPERATORS,
    ShellToken,
    plain_token,
)

__all__ = ["logical_commands"]

_COMMAND_SEPARATORS: typ.Final[frozenset[str]] = frozenset({"&&", "&", "||", ";", "|"})
_LINE_BREAK: typ.Final[re.Pattern[str]] = re.compile(r"\r\n|\r|\n")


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
    current.append(plain_token(prefix, state.joined_start))
    return token


def _flush_pending(state: _LineState, current: list[ShellToken]) -> None:
    """Append a pending continued word before the final command is closed."""
    if state.joined_prefix is not None:
        current.append(plain_token(state.joined_prefix, state.joined_start))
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
            current.append(plain_token(state.joined_prefix, state.joined_start))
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
    joined = plain_token(f"{prefix}{token.text}", start)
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
