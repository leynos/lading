"""Classify Cargo command arguments for the documentation rewriter.

This module owns the positional and option classification of one recognized
Cargo command. It records each positional crate specification and the last
``--version``/``--vers`` value, while excluding values consumed by options and
by shell redirections. Command recognition and span editing live in
:mod:`lading.commands.bump_commands`.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands.bump_command_options import (
    OPTIONAL_VALUE_OPTIONS,
    VALUE_OPTIONS,
)
from lading.commands.bump_command_tokens import (
    REDIRECTION_OPERATORS,
    ShellToken,
)

__all__ = ["Positional", "scan_arguments"]

_VERSION_OPTIONS: typ.Final[frozenset[str]] = frozenset({"--vers", "--version"})
_OPTIONAL_VALUE_STEP: typ.Final[int] = 3
_VALUE_OPTION_STEP: typ.Final[int] = 2
_FLAG_STEP: typ.Final[int] = 1


@dc.dataclass(frozen=True, slots=True)
class Positional:
    """A crate specification parsed from a positional argument.

    Attributes
    ----------
    crate : str
        The crate name, or the raw token text when it cannot be parsed.
    version : str | None
        The attached ``@version`` text, or ``None`` when the token has no
        attached version or is not editable.
    version_start : int
        Offset of the attached version, when one was parsed.
    version_end : int
        Offset just past the attached version, when one was parsed.
    is_eligible : bool
        Whether the positional precedes ``--`` and may be edited. Positionals
        after the terminator still count towards the single-positional rule.
    """

    crate: str
    version: str | None = None
    version_start: int = 0
    version_end: int = 0
    is_eligible: bool = True


def scan_arguments(
    tokens: cabc.Sequence[ShellToken], subcommand: str
) -> tuple[list[Positional], ShellToken | None]:
    """Classify arguments, returning positionals and the last version value.

    Parameters
    ----------
    tokens : cabc.Sequence[ShellToken]
        Tokens after the recognized subcommand.
    subcommand : str
        The recognized Cargo subcommand, selecting the option vocabulary.

    Returns
    -------
    tuple[list[Positional], ShellToken | None]
        The positional crate specifications, including ineligible ones after
        ``--``, and the last ``--version``/``--vers`` value token when present.
    """
    options = VALUE_OPTIONS[subcommand]
    optional = OPTIONAL_VALUE_OPTIONS[subcommand]
    positionals: list[Positional] = []
    version_token: ShellToken | None = None
    after_terminator = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        text = _argument_text(token)
        skip = _redirection_span(tokens, index)
        if skip:
            index += skip
            continue
        if after_terminator:
            positionals.append(_parse_positional(token, is_eligible=False))
            index += 1
            continue
        if text == "--":
            after_terminator = True
            index += 1
            continue
        if text in _VERSION_OPTIONS:
            version_token, index = _version_option(tokens, index)
            continue
        step = _option_step(text, options, optional)
        if step is not None:
            index = _option_step_end(tokens, index, step)
            continue
        positionals.append(_parse_positional(token))
        index += 1
    return positionals, version_token


def _argument_text(token: ShellToken) -> str:
    """Return the text used to classify an argument token.

    Shell quote removal applies to option identity even when the token is not
    safe to edit. A token containing a backslash stays opaque rather than
    guessing at the removal.

    Returns
    -------
    str
        The text used to decide whether the token is an option or positional.
    """
    if token.is_editable:
        return token.value
    return _decode_shell_text(token.text)


def _decode_shell_text(text: str) -> str:
    """Return ``text`` after shell quote removal and backslash decoding."""
    result: list[str] = []
    index = 0
    while index < len(text):
        character = text[index]
        if character == "\\" and index + 1 < len(text):
            result.append(text[index + 1])
            index += 2
            continue
        if character not in "'\"":
            result.append(character)
        index += 1
    return "".join(result)


def _is_descriptor_redirection(tokens: cabc.Sequence[ShellToken], index: int) -> bool:
    """Return whether ``tokens[index]`` prefixes an adjacent redirection."""
    if not tokens[index].text.isdigit() or index + 1 >= len(tokens):
        return False
    operator = tokens[index + 1]
    return (
        tokens[index].end == operator.start and operator.text in REDIRECTION_OPERATORS
    )


def _version_option(
    tokens: cabc.Sequence[ShellToken], index: int
) -> tuple[ShellToken | None, int]:
    """Return a version value after ``index`` and the next argument index."""
    value_index = _next_argument_index(tokens, index + 1)
    value = tokens[value_index] if value_index < len(tokens) else None
    return value, value_index + 1


def _next_argument_index(tokens: cabc.Sequence[ShellToken], start: int) -> int:
    """Return the next token index that is not part of a redirection."""
    index = start
    while index < len(tokens):
        skip = _redirection_span(tokens, index)
        if skip:
            index += skip
            continue
        return index
    return len(tokens)


def _redirection_span(tokens: cabc.Sequence[ShellToken], index: int) -> int:
    """Return how many tokens a redirection at ``index`` consumes."""
    if _is_descriptor_redirection(tokens, index):
        return 3
    if tokens[index].text in REDIRECTION_OPERATORS:
        return 2
    return 0


def _option_step(
    text: str, options: frozenset[str], optional: frozenset[str]
) -> int | None:
    """Return how many tokens an option consumes, or ``None`` for a positional."""
    if text in optional:
        return _OPTIONAL_VALUE_STEP
    if text in options:
        return _VALUE_OPTION_STEP
    return _FLAG_STEP if _is_attached_or_flag(text) else None


def _option_step_end(tokens: cabc.Sequence[ShellToken], index: int, step: int) -> int:
    """Return the argument index after an option of the classified ``step``."""
    if step == _OPTIONAL_VALUE_STEP:
        return _optional_option_end(tokens, index + 1)
    if step == _VALUE_OPTION_STEP:
        return _next_argument_index(tokens, index + 1) + 1
    return index + 1


def _optional_option_end(tokens: cabc.Sequence[ShellToken], start: int) -> int:
    """Return the index after an optional option's value, when one is present."""
    value_index = _next_argument_index(tokens, start)
    if value_index < len(tokens) and not _argument_text(tokens[value_index]).startswith(
        "-"
    ):
        return value_index + 1
    return value_index


def _is_attached_or_flag(text: str) -> bool:
    """Return whether ``text`` is an attached option or a flag."""
    if text.startswith("--") and "=" in text:
        return True
    return text.startswith("-") and text != "-"


def _parse_positional(token: ShellToken, *, is_eligible: bool = True) -> Positional:
    """Return the crate name and attached version of a positional token."""
    if not token.is_editable:
        return Positional(crate=token.text, is_eligible=is_eligible)
    crate, separator, version = token.value.partition("@")
    if not separator:
        return Positional(crate=token.value, is_eligible=is_eligible)
    version_start = token.value_start + len(crate) + 1
    return Positional(
        crate=crate,
        version=version,
        version_start=version_start,
        version_end=version_start + len(version),
        is_eligible=is_eligible,
    )
