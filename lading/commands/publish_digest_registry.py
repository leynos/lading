"""Enforce the crates.io boundary of checked publication.

Combine environment and configuration defaults for the workspace and
its crates. The publication coordinator calls these guards before
pre-flight and after staging, where ancestor configuration can differ.
"""

import collections.abc as cabc
import typing as typ

from lading.commands import publish_digest_config
from lading.commands.publish_cargo_config_files import configured_registry_defaults
from lading.commands.publish_digest_mode import DigestMode
from lading.commands.publish_staging_tree import resolve_staged_crate_root

if typ.TYPE_CHECKING:
    import pathlib

    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_plan import PublishPlan


def registry_defaults_at(
    starts: cabc.Iterable[tuple[str, pathlib.Path]],
    environment: publish_digest_config.CargoEnvironment,
    *,
    read: cabc.Callable[
        [pathlib.Path, pathlib.Path | None], cabc.Iterable[str | None]
    ] = configured_registry_defaults,
) -> cabc.Iterator[publish_digest_config.RegistryDefault]:
    """Resolve registry inputs for the policy through the supplied adapter.

    Yields
    ------
    RegistryDefault
        The effective registry and its location label for each Cargo invocation.
    """
    for label, start in starts:
        configured = (
            () if environment.default_registry else read(start, environment.cargo_home)
        )
        default = publish_digest_config.effective_default_registry(
            environment.default_registry, configured
        )
        yield publish_digest_config.RegistryDefault(label, default)


def refuse_staged_defaults(
    plan: PublishPlan,
    staging_root: pathlib.Path,
    environment: CargoEnvironment,
    *,
    mode: DigestMode = DigestMode.CHECKING,
) -> None:
    """Refuse an alternate default registry that only the staged paths see.

    Cargo runs from the staged crate roots, whose ancestors (the staging
    directory's parents) differ from the checkout's, so configuration there is
    invisible to the check made before staging. This runs after staging and
    before anything is packaged.
    """
    starts = [("the staged workspace", staging_root)]
    starts += [
        (
            f"staged crate {crate.name}",
            resolve_staged_crate_root(crate, plan, staging_root),
        )
        for crate in plan.publishable
    ]
    publish_digest_config.refuse_alternate_default_at(
        registry_defaults_at(starts, environment), mode=mode
    )


def require_checkout_registries(
    plan: PublishPlan,
    environment: CargoEnvironment,
    *,
    mode: DigestMode = DigestMode.CHECKING,
) -> None:
    """Reject a registry override before pre-flight mutates the checkout."""
    starts = [("the workspace", plan.workspace_root)]
    starts.extend(
        (f"crate {crate.name}", crate.root_path) for crate in plan.publishable
    )
    publish_digest_config.refuse_alternate_default_at(
        registry_defaults_at(starts, environment), mode=mode
    )
