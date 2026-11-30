r"""Rewrite Cargo install commands inside configured Markdown fences.

The TOML documentation pass rewrites manifests shown in TOML fences. Shell
instructions are just as common, and a command a reader copies must not keep an
old version after a bump. This module adds an opt-in command pass for fences
whose language the user configured.

Every edit is a lossless span replacement: the fence text is tokenized without
being re-serialised, so quoting, whitespace, comments, and line continuations
survive. Only a positional ``<crate>@<version>`` version or the value of
``--version`` / ``--vers`` is replaced. The pass never rewrites a command it
cannot classify confidently, and it reports change semantically rather than by
comparing the resulting text.

Examples
--------
>>> rewrite_markdown_command_fences(
...     "```console\n$ cargo add alpha@1.0.0\n```\n",
...     {"alpha"},
...     "2.0.0",
...     ("console",),
... )[0]
'```console\n$ cargo add alpha@2.0.0\n```\n'
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands.bump_command_tokens import (
    ShellToken,
    logical_commands,
    tokenize_shell,
)
from lading.commands.bump_docs_markdown import replace_markdown_fences
from lading.commands.bump_toml_dependencies import compose_requirement

__all__ = ["rewrite_markdown_command_fences"]

_SUBCOMMANDS: typ.Final[frozenset[str]] = frozenset({"add", "binstall", "install"})
_VERSION_OPTIONS: typ.Final[frozenset[str]] = frozenset({"--vers", "--version"})
_SHELL_EXPANSION_CHARACTERS: typ.Final[frozenset[str]] = frozenset("${}`")

# Options that consume the following token. Cargo's help is the source for each
# set. ``--version`` and ``--vers`` are handled separately because their value
# may be rewritten. An option with an attached value (``--opt=value``) is one
# token and therefore never mistaken for a crate specification.
_VALUE_OPTIONS: typ.Final[dict[str, frozenset[str]]] = {
    "add": frozenset({
        "--base",
        "--branch",
        "--color",
        "--config",
        "--features",
        "-F",
        "--git",
        "--manifest-path",
        "-m",
        "--package",
        "-p",
        "--path",
        "--registry",
        "--rename",
        "--rev",
        "--tag",
        "--target",
        "-Z",
    }),
    "install": frozenset({
        "--bin",
        "--branch",
        "--color",
        "--config",
        "--example",
        "--features",
        "-F",
        "--git",
        "--index",
        "-j",
        "--jobs",
        "--manifest-path",
        "-m",
        "--message-format",
        "--path",
        "--profile",
        "--registry",
        "--rev",
        "--root",
        "--tag",
        "--target",
        "--target-dir",
        "-Z",
    }),
    "binstall": frozenset({
        "--bin",
        "--bin-dir",
        "--branch",
        "--color",
        "--config",
        "--disable-strategies",
        "--git",
        "--github-token",
        "--index",
        "--install-path",
        "--log-level",
        "--manifest-path",
        "--maximum-resolution-timeout",
        "--min-tls-version",
        "--pkg-fmt",
        "--pkg-url",
        "--rate-limit",
        "--registry",
        "--root",
        "--root-certificates",
        "--settings",
        "--strategies",
        "--tag",
        "--targets",
        "-Z",
    }),
}


@dc.dataclass(frozen=True, slots=True)
class _Positional:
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
    """

    crate: str
    version: str | None = None
    version_start: int = 0
    version_end: int = 0


@dc.dataclass(frozen=True, slots=True)
class _Edit:
    """One replacement of a source span.

    Attributes
    ----------
    start : int
        Offset of the first replaced character.
    end : int
        Offset just past the last replaced character.
    replacement : str
        Text that replaces the span.
    """

    start: int
    end: int
    replacement: str


def rewrite_markdown_command_fences(
    markdown_text: str,
    dependency_targets: cabc.Collection[str],
    target_version: str,
    languages: cabc.Collection[str],
) -> tuple[str, bool]:
    r"""Rewrite Cargo command versions in fences of ``languages``.

    Parameters
    ----------
    markdown_text
        Markdown source that may contain command fences.
    dependency_targets
        Names of crates whose command versions may be rewritten.
    target_version
        Version to apply to each eligible version span.
    languages
        Fence languages to scan. Matching is case-insensitive because the
        shared fence scanner compares info-string words that way.

    Returns
    -------
    tuple[str, bool]
        The rewritten text, and whether any version span was replaced. The
        flag is semantic: it records an applied edit rather than comparing the
        returned text with the input.

    Examples
    --------
    >>> rewrite_markdown_command_fences(
    ...     "```console\ncargo install alpha --version 1.0.0\n```\n",
    ...     {"alpha"},
    ...     "2.0.0",
    ...     ("console",),
    ... )
    ('```console\ncargo install alpha --version 2.0.0\n```\n', True)
    """
    if not languages or not dependency_targets:
        return markdown_text, False

    changed = False
    targets = frozenset(dependency_targets)

    def _apply(snippet: str) -> str:
        """Rewrite one fence body and record whether it changed."""
        nonlocal changed
        replacement, snippet_changed = _rewrite_command_fence(
            snippet, targets, target_version
        )
        if snippet_changed:
            changed = True
        return replacement

    for language in languages:
        markdown_text = replace_markdown_fences(markdown_text, language, _apply)
    return markdown_text, changed


def _rewrite_command_fence(
    content: str,
    dependency_targets: cabc.Collection[str],
    target_version: str,
) -> tuple[str, bool]:
    """Return one fence body with eligible command versions rewritten."""
    edits = [
        edit
        for command in logical_commands(content, tokenize_shell(content))
        for edit in _command_edits(command, dependency_targets, target_version)
    ]
    if not edits:
        return content, False
    return _apply_edits(content, edits), True


def _command_edits(
    tokens: cabc.Sequence[ShellToken],
    dependency_targets: cabc.Collection[str],
    target_version: str,
) -> list[_Edit]:
    """Return the version edits a recognised Cargo command needs."""
    recognised = _recognize_command(tokens)
    if recognised is None:
        return []
    subcommand, argument_start = recognised
    positionals, version_token = _scan_arguments(tokens[argument_start:], subcommand)
    edits = _attached_edits(positionals, dependency_targets, target_version)
    if len(positionals) != 1 or version_token is None:
        return edits
    positional = positionals[0]
    if positional.crate not in dependency_targets or positional.version is not None:
        return edits
    edit = _value_edit(version_token, target_version)
    if edit is not None:
        edits.append(edit)
    return edits


def _recognize_command(
    tokens: cabc.Sequence[ShellToken],
) -> tuple[str, int] | None:
    """Return the Cargo subcommand and its first argument index, if any."""
    index = 1 if tokens and tokens[0].text == "$" else 0
    if not _is_word(tokens, index, "cargo"):
        return None
    index = _skip_toolchain(tokens, index + 1)
    if index >= len(tokens) or not tokens[index].is_editable:
        return None
    subcommand = tokens[index].value
    if subcommand not in _SUBCOMMANDS:
        return None
    return subcommand, index + 1


def _skip_toolchain(tokens: cabc.Sequence[ShellToken], index: int) -> int:
    """Return the index after an optional ``+toolchain`` selector."""
    if index >= len(tokens) or not tokens[index].is_editable:
        return index
    return index + 1 if tokens[index].value.startswith("+") else index


def _is_word(tokens: cabc.Sequence[ShellToken], index: int, word: str) -> bool:
    """Return whether ``tokens[index]`` is the editable word ``word``."""
    return (
        index < len(tokens)
        and tokens[index].is_editable
        and tokens[index].value == word
    )


def _scan_arguments(
    tokens: cabc.Sequence[ShellToken], subcommand: str
) -> tuple[list[_Positional], ShellToken | None]:
    """Classify arguments, returning positionals and the last version value."""
    options = _VALUE_OPTIONS[subcommand]
    positionals: list[_Positional] = []
    version_token: ShellToken | None = None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        text = token.value if token.is_editable else token.text
        if text == "--":
            break
        if text in _VERSION_OPTIONS:
            version_token = tokens[index + 1] if index + 1 < len(tokens) else None
            index += 2
            continue
        if text.startswith("--") and "=" in text:
            index += 1
            continue
        if text in options:
            index += 2
            continue
        if text.startswith("-") and text != "-":
            index += 1
            continue
        positionals.append(_parse_positional(token))
        index += 1
    return positionals, version_token


def _parse_positional(token: ShellToken) -> _Positional:
    """Return the crate name and attached version of a positional token."""
    if not token.is_editable:
        return _Positional(crate=token.text)
    crate, separator, version = token.value.partition("@")
    if not separator:
        return _Positional(crate=token.value)
    version_start = token.value_start + len(crate) + 1
    return _Positional(
        crate=crate,
        version=version,
        version_start=version_start,
        version_end=version_start + len(version),
    )


def _attached_edits(
    positionals: cabc.Sequence[_Positional],
    dependency_targets: cabc.Collection[str],
    target_version: str,
) -> list[_Edit]:
    """Return edits for ``<crate>@<version>`` positionals that name targets."""
    edits: list[_Edit] = []
    for positional in positionals:
        if positional.crate not in dependency_targets or positional.version is None:
            continue
        edit = _span_edit(
            positional.version,
            positional.version_start,
            positional.version_end,
            target_version,
        )
        if edit is not None:
            edits.append(edit)
    return edits


def _value_edit(token: ShellToken, target_version: str) -> _Edit | None:
    """Return the edit for a ``--version`` or ``--vers`` value token."""
    if not token.is_editable:
        return None
    return _span_edit(token.value, token.value_start, token.value_end, target_version)


def _span_edit(
    existing: str, start: int, end: int, target_version: str
) -> _Edit | None:
    """Return an edit that composes ``existing`` with ``target_version``."""
    if not _is_rewritable(existing):
        return None
    replacement = compose_requirement(existing, target_version)
    if replacement == existing:
        return None
    return _Edit(start=start, end=end, replacement=replacement)


def _is_rewritable(version: str) -> bool:
    """Return whether a version value can be composed safely."""
    return (
        any(character.isdigit() for character in version)
        and "," not in version
        and not any(character.isspace() for character in version)
        and not any(character in _SHELL_EXPANSION_CHARACTERS for character in version)
    )


def _apply_edits(content: str, edits: cabc.Sequence[_Edit]) -> str:
    """Apply non-overlapping edits from the last span to the first."""
    for edit in sorted(edits, key=lambda item: item.start, reverse=True):
        content = f"{content[: edit.start]}{edit.replacement}{content[edit.end :]}"
    return content
