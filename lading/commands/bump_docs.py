r"""Documentation processing utilities for version bumping.

This module provides utilities for updating version references within Markdown
documentation files. It scans fenced TOML code blocks (e.g., Cargo.toml
snippets in README files) and rewrites version entries to match the target
workspace version. When ``bump.documentation.command_languages`` is set, it
also rewrites versions in ``cargo add``, ``cargo install``, and
``cargo binstall`` commands inside fences of those languages. The exported
``prepare_documentation_updates`` returns ``(path, text)`` rows;
``_prepare_documentation_updates_with_sources`` is the private worker that also
returns the source text it read, so the documentation preview and the write
share one snapshot. The rewriting helpers ``rewrite_markdown_toml_fences`` and
``update_toml_snippet_versions`` remain independently testable.

Examples
--------
>>> import tempfile
>>> from pathlib import Path
>>> from lading import config
>>> from lading.commands import bump_docs
>>> with tempfile.TemporaryDirectory() as directory:
...     workspace = Path(directory)
...     _ = (workspace / "README.md").write_text(
...         '```toml\n[dependencies]\nmy-crate = "1.0.0"\n```\n',
...         encoding="utf-8",
...     )
...     documentation = config.DocumentationConfig(globs=("README.md",))
...     request = bump_docs.DocumentationUpdateRequest(
...         target_version="1.2.0",
...         updated_crates=frozenset({"my-crate"}),
...         read_source=lambda path: path.path.read_text(encoding="utf-8"),
...     )
...     updates = bump_docs.prepare_documentation_updates(
...         workspace, documentation, request
...     )
...     [path.relative.as_posix() for path, _content in updates]
['README.md']
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands.bump_commands import rewrite_markdown_command_fences
from lading.commands.bump_docs_dependencies import update_toml_snippet_dependencies
from lading.commands.bump_docs_fences import (
    rewrite_markdown_toml_fences,
    update_toml_snippet_versions,
)
from lading.utils.confinement import (
    ConfinedPath,
    GlobOptions,
    MatchExpectation,
    UnmatchedPolicy,
    expand_confined_glob,
)
from lading.utils.text import normalize_newlines

__all__ = [
    "DocumentationUpdateRequest",
    "prepare_documentation_updates",
    "rewrite_markdown_toml_fences",
    "update_toml_snippet_dependencies",
    "update_toml_snippet_versions",
]

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from pathlib import Path

    from lading import config as config_module


@dc.dataclass(frozen=True, slots=True)
class DocumentationUpdateRequest:
    """Inputs that describe one documentation-update pass.

    Attributes
    ----------
    target_version : str
        Version to apply inside matching TOML fences.
    updated_crates : frozenset[str]
        Names of crates whose dependency entries should be updated.
    read_source : cabc.Callable[[ConfinedPath], str]
        Reader that returns the current or earlier proposed source text, with
        newline sequences intact. The rewrite normalizes them to LF.
    """

    target_version: str
    updated_crates: frozenset[str]
    read_source: cabc.Callable[[ConfinedPath], str]


def _documentation_matches(
    workspace_root: Path, pattern: str, *, key: str
) -> tuple[ConfinedPath, ...]:
    """Expand one documentation pattern under the confined file policy."""
    return expand_confined_glob(
        workspace_root,
        pattern,
        key=key,
        options=GlobOptions(
            expect=MatchExpectation.REGULAR_FILE,
            unmatched=UnmatchedPolicy.IGNORE,
        ),
    )


def prepare_documentation_updates(
    workspace_root: Path,
    documentation: config_module.DocumentationConfig,
    request: DocumentationUpdateRequest,
) -> tuple[tuple[ConfinedPath, str], ...]:
    """Return the documentation writes a bump should perform.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root.
    documentation : config_module.DocumentationConfig
        Configured glob, exclusion, and command fence language patterns.
    request : DocumentationUpdateRequest
        Target version, crate names, and the reader for selected files.

    Returns
    -------
    tuple[tuple[ConfinedPath, str], ...]
        Confined paths and their complete rewritten text, sorted by display
        path. Excluded files and files without a change are omitted.

    Raises
    ------
    UnsafeBumpTargetError
        If a pattern escapes the workspace or matches a symlink or special
        file.
    BumpTargetExaminationError
        If a directory or selected file cannot be examined.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by expand_confined_glob
    return tuple(
        (path, updated_text)
        for path, _source, updated_text in _prepare_documentation_updates_with_sources(
            workspace_root, documentation, request
        )
    )


def _prepare_documentation_updates_with_sources(
    workspace_root: Path,
    documentation: config_module.DocumentationConfig,
    request: DocumentationUpdateRequest,
) -> tuple[tuple[ConfinedPath, str, str], ...]:
    """Return each documentation write with the source text it read.

    The extra source value lets a caller show exactly what the rewrite
    consumed without reading the file a second time, which could observe a
    different file and leave a preview that does not match the plan.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root.
    documentation : config_module.DocumentationConfig
        Configured glob, exclusion, and command fence language patterns.
    request : DocumentationUpdateRequest
        Target version, crate names, and the reader for selected files.

    Returns
    -------
    tuple[tuple[ConfinedPath, str, str], ...]
        Confined paths, the exact source text read, and their complete
        rewritten text, sorted by display path. Excluded files and files
        without a change are omitted.

    Raises
    ------
    UnsafeBumpTargetError
        If a pattern escapes the workspace or matches a symlink or special
        file.
    BumpTargetExaminationError
        If a directory or selected file cannot be examined.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by expand_confined_glob
    dependency_targets = {name for name in request.updated_crates if name}
    excluded = _excluded_parts(workspace_root, documentation.exclude)
    updates: list[tuple[ConfinedPath, str, str]] = []
    for match in _documentation_targets(
        workspace_root, documentation.globs, excluded=excluded
    ):
        source = request.read_source(match)
        updated_text, changed = _rewrite_source(
            source, documentation, dependency_targets, request.target_version
        )
        if not changed:
            continue
        updates.append((match, source, updated_text))
    return tuple(sorted(updates, key=lambda update: update[0].display))


def _documentation_targets(
    workspace_root: Path,
    patterns: tuple[str, ...],
    *,
    excluded: frozenset[tuple[str, ...]],
) -> cabc.Iterator[ConfinedPath]:
    """Yield each included match once, skipping excluded component sets."""
    seen: set[tuple[str, ...]] = set()
    for index, pattern in enumerate(patterns):
        for match in _documentation_matches(
            workspace_root, pattern, key=f"bump.documentation.globs[{index}]"
        ):
            if match.parts in seen or match.parts in excluded:
                continue
            seen.add(match.parts)
            yield match


def _rewrite_source(
    source: str,
    documentation: config_module.DocumentationConfig,
    dependency_targets: cabc.Collection[str],
    target_version: str,
) -> tuple[str, bool]:
    """Rewrite TOML and configured command fences in one source text."""
    updated_text, changed = rewrite_markdown_toml_fences(
        normalize_newlines(source), dependency_targets, target_version
    )
    if not documentation.command_languages:
        return updated_text, changed
    updated_text, commands_changed = rewrite_markdown_command_fences(
        updated_text,
        dependency_targets,
        target_version,
        documentation.command_languages,
    )
    return updated_text, changed or commands_changed


def _excluded_parts(
    workspace_root: Path, patterns: tuple[str, ...]
) -> frozenset[tuple[str, ...]]:
    """Return the component sets excluded by ``patterns``."""
    excluded: set[tuple[str, ...]] = set()
    for index, pattern in enumerate(patterns):
        matches = _documentation_matches(
            workspace_root, pattern, key=f"bump.documentation.exclude[{index}]"
        )
        excluded.update(match.parts for match in matches)
    return frozenset(excluded)
