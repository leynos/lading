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


def _is_present(path: Path) -> bool:
    """Return whether ``path`` is there to read, keeping dangling symlinks."""
    return path.exists() or path.is_symlink()


def discovered_markdown(root: Path) -> list[str]:
    """Return the Markdown files ``markdownlint-cli2`` would lint, sorted.

    Git supplies the set: tracked files plus untracked files it does not
    ignore, which is the same population ``make check-fmt`` formats.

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
