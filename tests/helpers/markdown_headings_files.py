"""Supply the Markdown file set that ``markdownlint-cli2`` actually lints.

The population is tracked and non-ignored untracked Markdown, minus the
``ignores`` in ``.markdownlint-cli2.jsonc``. Reading the configuration rather
than restating its patterns keeps one source of truth: a change to the JSONC
flows into every contract that consumes these helpers.

A tracked path whose deletion is not yet staged is still in Git's index but has
no file to read, so it is dropped here rather than failing a scan; a path that
exists but cannot be read still reaches the read and fails there.
"""

import collections.abc as cabc
import json
import re
import shutil
import subprocess
import typing as typ
from pathlib import Path, PurePosixPath

__all__ = [
    "MARKDOWNLINT_CONFIG",
    "discovered_markdown",
    "ignores",
    "is_ignored",
    "strip_json_comments",
]

MARKDOWNLINT_CONFIG = ".markdownlint-cli2.jsonc"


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


#: One JSONC token: a string (kept), or a line or block comment (dropped).
#: Matching the string alternative first is what keeps ``//`` inside a string
#: from being read as a comment, and an escaped quote from ending one early. A
#: block comment that never closes is matched to the end of the text.
_JSONC_TOKEN = re.compile(
    r'(?P<string>"(?:\\.|[^"\\])*")'
    r"|(?P<line>//[^\n]*)"
    r"|(?P<block>/\*.*?(?:\*/|$))",
    re.DOTALL,
)


def _kept_token(match: re.Match[str]) -> str:
    """Return a matched string token, and nothing for a comment."""
    return match.group("string") or ""


def strip_json_comments(text: str) -> str:
    """Remove ``//`` and ``/* */`` comments that sit outside JSON strings.

    Parameters
    ----------
    text : str
        The JSONC document.

    Returns
    -------
    str
        The text with comments removed, ready for :mod:`json`.
    """
    return _JSONC_TOKEN.sub(_kept_token, text)


def ignores(root: Path) -> tuple[str, ...]:
    """Return the ``ignores`` globs from the Markdownlint configuration.

    Parameters
    ----------
    root : Path
        The repository root holding ``.markdownlint-cli2.jsonc``.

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

    Parameters
    ----------
    relative : str
        A repository-relative POSIX path.
    patterns : collections.abc.Sequence[str]
        The ignore globs, as :func:`ignores` returns them.

    Returns
    -------
    bool
        Whether the path is excluded from linting.
    """
    path = PurePosixPath(relative)
    return any(path.full_match(pattern) for pattern in patterns)


def _is_readable_entry(path: Path) -> bool:
    """Return whether ``path`` has a directory entry to read.

    ``lstat`` distinguishes an absent path from one that cannot be inspected:
    on Python 3.14 both ``exists`` and ``is_symlink`` return ``False`` for any
    ``OSError``, which would drop an unreadable file from the scan silently.
    Only ``FileNotFoundError`` means "gone"; every other error is re-raised so
    the contract fails loudly, as its module docstring promises. A dangling
    symlink still has a directory entry and is kept, failing later at the read.

    Returns
    -------
    bool
        Whether the entry exists, or a non-absence error prevented the check.
    """
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def discovered_markdown(root: Path) -> list[str]:
    """Return the ``*.md`` files Git tracks or leaves untracked, sorted.

    The population is every tracked file plus every untracked file Git does
    not ignore, whose name ends in the lowercase ``.md`` extension. That is
    narrower than ``make check-fmt``: ``mdtablefix --git`` also selects ``mdc``
    and ``markdown`` and folds the extension to lower case, so an uppercase
    ``.MD`` or a ``.markdown`` file is formatted but not scanned here. Every
    Markdown file in this repository is lowercase ``.md``; if one gains another
    spelling, widen the Git pathspec and the linter's ``globs`` together.

    Parameters
    ----------
    root : Path
        The repository root to query.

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
        if name and _is_readable_entry(root / name)
    )
