"""Select the registries a live publish would target.

Each publishable crate contributes one target: a sole ``package.publish``
registry, or the default registry as Cargo resolves it from that crate's own
configuration. The resolver in :mod:`lading.commands.publish_credentials`
checks each target against the crate's Cargo views.

Examples
--------
```python
from pathlib import Path

from lading.commands.publish_credential_targets import (
    CredentialTarget,
    ResolveContext,
    publish_targets,
)

context = ResolveContext(
    workspace_root=Path("."),
    configuration=LadingConfig(),
    environ={},
    staging_parent=None,
)
publish_targets(None, context)
```
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

from lading.commands import publish_cargo_config, publish_cargo_files
from lading.commands.publish_cargo_home import resolve_cargo_home

if typ.TYPE_CHECKING:
    from lading.config import LadingConfig
    from lading.workspace import WorkspaceCrate, WorkspaceGraph


@dc.dataclass(frozen=True, slots=True)
class ResolveContext:
    """The inputs shared by every per-crate credential check."""

    workspace_root: Path
    configuration: LadingConfig
    environ: cabc.Mapping[str, str]
    staging_parent: Path | None


@dc.dataclass(frozen=True, slots=True)
class CredentialTarget:
    """One publishable crate's target registry and configuration base."""

    registry: str
    crate_root: Path | None


def publish_targets(
    workspace: WorkspaceGraph | None, context: ResolveContext
) -> tuple[CredentialTarget, ...]:
    """Return one target per publishable crate, or the default when unknown."""
    if workspace is None:
        return (CredentialTarget(default_registry(context, crate_root=None), None),)
    excluded = set(context.configuration.publish.exclude)
    crates = tuple(
        crate
        for crate in workspace.crates
        if crate.publish and crate.name not in excluded
    )
    return tuple(target_for_crate(crate, context) for crate in crates)


def target_for_crate(
    crate: WorkspaceCrate, context: ResolveContext
) -> CredentialTarget:
    """Return the registry Cargo would publish ``crate`` to."""
    if len(crate.publish_registries) == 1:
        return CredentialTarget(crate.publish_registries[0], crate.root_path)
    return CredentialTarget(
        default_registry(context, crate_root=crate.root_path), crate.root_path
    )


def default_registry(context: ResolveContext, *, crate_root: Path | None) -> str:
    """Return the default registry as Cargo would resolve it for one crate."""
    base = crate_root or context.workspace_root
    cargo_home, _ = resolve_cargo_home(context.environ, base=base)
    configuration = publish_cargo_config.discover_cargo_configuration(
        context.workspace_root,
        cargo_home,
        options=publish_cargo_files.ConfigurationSearch(
            crate_root=crate_root,
            staging_parent=context.staging_parent,
            stage_exclude=context.configuration.publish.stage_exclude,
        ),
    )
    return publish_cargo_config.effective_default_registry(
        configuration, context.environ
    )


__all__ = [
    "CredentialTarget",
    "ResolveContext",
    "default_registry",
    "publish_targets",
]
