"""Manifest rewriting helpers for ``lading bump``.

Extracted from :mod:`lading.commands.bump` (issue #108). This module owns
per-manifest version and dependency-section rewriting. The ordered update
sequence is orchestrated by :mod:`lading.commands.bump_pipeline`, while
``bump`` derives the shared context passed to those pipeline stages.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands import bump_toml, bump_toml_dependencies
from lading.runtime import subprocess_runner

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from pathlib import Path

    from lading.commands.bump import BumpOptions
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate, WorkspaceGraph

_WORKSPACE_SELECTORS: typ.Final[tuple[tuple[str, ...], ...]] = (
    ("package",),
    ("workspace", "package"),
)

# Derived from the canonical section vocabulary so the kind mapping cannot
# drift from ``bump_toml_dependencies.DEPENDENCY_SECTIONS`` (issue #103).
_NORMAL_SECTION, _DEV_SECTION, _BUILD_SECTION = (
    bump_toml_dependencies.DEPENDENCY_SECTIONS
)

_DEPENDENCY_SECTION_BY_KIND: typ.Final[dict[str | None, str]] = {
    None: _NORMAL_SECTION,
    "normal": _NORMAL_SECTION,
    "dev": _DEV_SECTION,
    "build": _BUILD_SECTION,
}


@dc.dataclass(frozen=True, slots=True)
class _BumpContext:
    """Initialisation context for bump operations.

    Derived once by ``bump._initialize_bump_context`` and consumed by
    :mod:`lading.commands.bump_prepare`; the manifest-mutation contract lives
    with this extracted module rather than reaching back into ``bump``
    internals.
    """

    root_path: Path
    configuration: LadingConfig
    workspace: WorkspaceGraph
    base_options: BumpOptions
    workspace_manifest: Path
    excluded: frozenset[str]
    updated_crate_names: frozenset[str]
    trust: CargoTrustSnapshot | None = None
    runner: CommandRunner = subprocess_runner


def _determine_package_selectors(
    crate_name: str,
    excluded: cabc.Collection[str],
) -> tuple[tuple[str, ...], ...]:
    """Return package selectors for the crate, respecting exclusion rules."""
    return () if crate_name in excluded else (("package",),)


def _should_skip_crate_update(
    selectors: tuple[tuple[str, ...], ...],
    dependency_sections: cabc.Mapping[str, cabc.Collection[str]],
) -> bool:
    """Return whether a crate update can be skipped for lack of work."""
    return not selectors and not dependency_sections


@dc.dataclass(frozen=True, slots=True)
class ManifestRenderOptions:
    """Dependency-rewrite policy for one manifest render.

    Attributes
    ----------
    dependency_sections : cabc.Mapping[str, cabc.Collection[str]]
        Package dependency names to update, grouped by section.
    workspace_sections : cabc.Mapping[str, cabc.Collection[str]]
        ``[workspace.<section>]`` names to update, grouped by section. Keeping
        this map separate prevents a package alias from rewriting an unrelated
        workspace dependency that happens to share the alias.
    """

    dependency_sections: cabc.Mapping[str, cabc.Collection[str]] = dc.field(
        default_factory=dict
    )
    workspace_sections: cabc.Mapping[str, cabc.Collection[str]] = dc.field(
        default_factory=dict
    )


def render_manifest(
    manifest_path: Path,
    selectors: cabc.Iterable[tuple[str, ...]],
    target_version: str,
    options: ManifestRenderOptions,
) -> str | None:
    """Return ``manifest_path`` rewritten for the bump, or ``None`` unchanged.

    Parameters
    ----------
    manifest_path : Path
        Manifest to parse. It must already have passed confinement checks.
    selectors : cabc.Iterable[tuple[str, ...]]
        Table paths whose ``version`` key is assigned.
    target_version : str
        Version to apply.
    options : ManifestRenderOptions
        Dependency-rewrite policy.

    Returns
    -------
    str | None
        The complete rewritten text, or ``None`` when no value changed.
    """
    document = bump_toml.parse_manifest(manifest_path)
    changed = False
    for selector in selectors:
        table = bump_toml.select_table(document, selector)
        changed |= bump_toml.assign_version(table, target_version)
    if options.dependency_sections:
        changed |= bump_toml_dependencies.update_dependency_sections(
            document, options.dependency_sections, target_version
        )
    if options.workspace_sections:
        changed |= bump_toml_dependencies.update_workspace_dependency_sections(
            document, options.workspace_sections, target_version
        )
    return document.as_string() if changed else None


def _workspace_dependency_sections(
    updated_crates: cabc.Collection[str],
) -> dict[str, set[str]]:
    """Return dependency names to update for the workspace manifest."""
    crate_names = {name for name in updated_crates if name}
    if not crate_names:
        return {}
    return {
        section: set(crate_names)
        for section in bump_toml_dependencies.DEPENDENCY_SECTIONS
    }


def _dependency_sections_for_crate(
    crate: WorkspaceCrate,
    updated_crates: cabc.Collection[str],
) -> dict[str, set[str]]:
    """Return dependency names grouped by section for ``crate``."""
    if not crate.dependencies:
        return {}
    targets = {name for name in updated_crates if name}
    if not targets:
        return {}
    sections: dict[str, set[str]] = {}
    for dependency in crate.dependencies:
        if dependency.name not in targets:
            continue
        section = _DEPENDENCY_SECTION_BY_KIND.get(dependency.kind, _NORMAL_SECTION)
        # ``manifest_name`` preserves the dependency key used in the manifest.
        # When a crate is aliased (e.g. ``alpha-core = { package = "alpha" }``)
        # the workspace dependency name remains ``alpha`` while the manifest
        # entry becomes ``alpha-core``. Recording the manifest key ensures the
        # corresponding table entry can be located and updated.
        sections.setdefault(section, set()).add(dependency.manifest_name)
    return sections
