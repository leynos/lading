"""Shared helpers for the Cargo command documentation rewrite tests.

Both the command matrix and the shell-structure suites use the same fence
wrapper and rewrite entry point, so their defaults cannot drift apart.
"""

from lading.commands import bump_commands

__all__ = ["fence", "rewrite"]


def fence(body: str, language: str = "console") -> str:
    """Return ``body`` wrapped in a fenced code block."""
    return f"```{language}\n{body}```\n"


def rewrite(
    markdown: str,
    *,
    targets: tuple[str, ...] = ("alpha",),
    version: str = "2.0.0",
    languages: tuple[str, ...] = ("console",),
) -> tuple[str, bool]:
    """Rewrite ``markdown`` for the supplied targets and languages."""
    return bump_commands.rewrite_markdown_command_fences(
        markdown, set(targets), version, languages
    )
