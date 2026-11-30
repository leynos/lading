"""Select the registries a live publish would target.

Each publishable crate contributes one target: a sole ``package.publish``
registry, or the default registry as Cargo resolves it from that crate's own
configuration. The target carries the configuration it was derived from, so
the resolver in :mod:`lading.commands.publish_credentials` decides the
registry and the credential outcome from one read rather than two that could
disagree.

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
    """The inputs shared by every per-crate credential check.

    Attributes
    ----------
    workspace_root : Path
        Normalized workspace root.
    configuration : LadingConfig
        Active lading configuration, supplying ``publish.exclude`` and
        ``publish.stage_exclude``.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.
    staging_parent : Path | None
        Directory the staged workspace is created under, when known.
    """

    workspace_root: Path
    configuration: LadingConfig
    environ: cabc.Mapping[str, str]
    staging_parent: Path | None


@dc.dataclass(frozen=True, slots=True)
class CredentialTarget:
    """One publishable crate's target registry and the view it came from.

    Attributes
    ----------
    registry : str
        Registry Cargo would publish the crate to.
    crate_root : Path | None
        The crate's directory, or :data:`None` when no crate is known.
    crate : str | None
        Crate name, used to attribute a failure to the crate that needs
        repair. :data:`None` when no crate is known.
    configuration : publish_cargo_config.CargoConfiguration
        Merged Cargo configuration the registry was resolved from.
    cargo_home : Path
        Effective Cargo home for this crate.
    cargo_home_is_relative : bool
        Whether ``CARGO_HOME`` was a relative path.
    """

    registry: str
    crate_root: Path | None
    crate: str | None
    configuration: publish_cargo_config.CargoConfiguration
    cargo_home: Path
    cargo_home_is_relative: bool


def publish_targets(
    workspace: WorkspaceGraph | None, context: ResolveContext
) -> tuple[CredentialTarget, ...]:
    """Return one target per publishable crate, or the default when unknown."""
    if workspace is None:
        return (_default_target(context),)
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
    configuration, cargo_home, is_relative = _crate_configuration(
        context, crate.root_path
    )
    if len(crate.publish_registries) == 1:
        registry = crate.publish_registries[0]
    else:
        registry = publish_cargo_config.effective_default_registry(
            configuration, context.environ
        )
    return CredentialTarget(
        registry=registry,
        crate_root=crate.root_path,
        crate=crate.name,
        configuration=configuration,
        cargo_home=cargo_home,
        cargo_home_is_relative=is_relative,
    )


def default_registry(context: ResolveContext, *, crate_root: Path | None) -> str:
    """Return the default registry as Cargo would resolve it for one crate."""
    configuration, _home, _relative = _crate_configuration(context, crate_root)
    return publish_cargo_config.effective_default_registry(
        configuration, context.environ
    )


def _default_target(context: ResolveContext) -> CredentialTarget:
    """Return the target checked when no workspace graph is available."""
    configuration, cargo_home, is_relative = _crate_configuration(context, None)
    return CredentialTarget(
        registry=publish_cargo_config.effective_default_registry(
            configuration, context.environ
        ),
        crate_root=None,
        crate=None,
        configuration=configuration,
        cargo_home=cargo_home,
        cargo_home_is_relative=is_relative,
    )


def _crate_configuration(
    context: ResolveContext, crate_root: Path | None
) -> tuple[publish_cargo_config.CargoConfiguration, Path, bool]:
    """Return the crate's Cargo configuration and effective Cargo home."""
    base = crate_root or context.workspace_root
    cargo_home, is_relative = resolve_cargo_home(context.environ, base=base)
    configuration = publish_cargo_config.discover_cargo_configuration(
        context.workspace_root,
        cargo_home,
        options=publish_cargo_files.ConfigurationSearch(
            crate_root=crate_root,
            staging_parent=context.staging_parent,
            stage_exclude=context.configuration.publish.stage_exclude,
        ),
    )
    return configuration, cargo_home, is_relative


__all__ = [
    "CredentialTarget",
    "ResolveContext",
    "default_registry",
    "publish_targets",
    "target_for_crate",
]
