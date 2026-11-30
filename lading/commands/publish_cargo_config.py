"""Merge Cargo configuration and predict the credential source Cargo uses.

This is the policy half of the Cargo credential reader. It merges the layers
that :mod:`lading.commands.publish_cargo_files` discovers, resolves the
default registry and provider chain, and answers whether an environment
variable, a credentials file, or a configuration file holds a token.

The module never retains a token value. Every query returns a boolean or a
provider identifier, so callers cannot log or retain a secret. The documented
Cargo rules reproduced here are:

- Environment variables override configuration files.
- Deeper configuration directories take precedence; the Cargo home is the
  lowest priority. Arrays join in increasing precedence order.
- ``CARGO_REGISTRY_DEFAULT`` outranks ``registry.default``.

Provider precedence and alias resolution live in
:mod:`lading.commands.publish_cargo_providers`.

Examples
--------
```python
from pathlib import Path

from lading.commands.publish_cargo_config import discover_cargo_configuration

configuration = discover_cargo_configuration(Path("."), Path.home() / ".cargo")
configuration.default_registry is None
```
"""

import collections.abc as cabc
import dataclasses as dc
from pathlib import Path

from lading.commands.publish_cargo_files import (
    CargoConfigLayer,
    ConfigurationSearch,
    CredentialFile,
    ProviderSpec,
    read_configuration_layers,
)
from lading.commands.publish_cargo_providers import (
    BUILT_IN_PROVIDERS as BUILT_IN_PROVIDERS,
)
from lading.commands.publish_cargo_providers import (
    CARGO_PLAINTEXT_PROVIDER as CARGO_PLAINTEXT_PROVIDER,
)
from lading.commands.publish_cargo_providers import (
    CRATES_IO_REGISTRY as CRATES_IO_REGISTRY,
)
from lading.commands.publish_cargo_providers import (
    DEFAULT_REGISTRY as DEFAULT_REGISTRY,
)
from lading.commands.publish_cargo_providers import (
    credential_alias_variable as credential_alias_variable,
)
from lading.commands.publish_cargo_providers import (
    provider_identifier as provider_identifier,
)
from lading.commands.publish_cargo_providers import (
    registry_provider_variable as registry_provider_variable,
)
from lading.commands.publish_cargo_providers import (
    registry_token_variable as registry_token_variable,
)
from lading.commands.publish_cargo_providers import (
    resolve_provider_chain as resolve_provider_chain,
)


@dc.dataclass(frozen=True, slots=True)
class CargoConfiguration:
    """The merged credential-relevant Cargo configuration.

    Attributes
    ----------
    layers : tuple[CargoConfigLayer, ...]
        Parsed files in increasing precedence order: the Cargo home first, the
        outermost ancestor next, and the workspace root last.
    default_registry : str | None
        Effective ``registry.default`` before environment overrides.
    global_providers : tuple[ProviderSpec, ...] | None
        Merged ``registry.global-credential-providers``; ``None`` when no layer
        configured the key.
    crates_io_provider : ProviderSpec | None
        Effective ``registry.credential-provider``.
    registry_providers : cabc.Mapping[str, ProviderSpec]
        Effective per-registry credential providers.
    crates_io_token_present : bool
        Whether any layer configured a non-empty ``registry.token``.
    registry_tokens : frozenset[str]
        Registry names for which any layer configured a non-empty token.
    credential_aliases : cabc.Mapping[str, ProviderSpec]
        Effective credential provider aliases.
    registry_indexes : cabc.Mapping[str, str]
        Effective ``registries.<name>.index`` URL per registry. Cargo resolves
        a registry's credential name by this URL.
    """

    layers: tuple[CargoConfigLayer, ...]
    default_registry: str | None
    global_providers: tuple[ProviderSpec, ...] | None
    crates_io_provider: ProviderSpec | None
    registry_providers: cabc.Mapping[str, ProviderSpec]
    crates_io_token_present: bool
    registry_tokens: frozenset[str]
    credential_aliases: cabc.Mapping[str, ProviderSpec]
    registry_indexes: cabc.Mapping[str, str]


def discover_cargo_configuration(
    workspace_root: Path,
    cargo_home: Path,
    *,
    options: ConfigurationSearch | None = None,
) -> CargoConfiguration:
    """Return the merged Cargo configuration one publish would read.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the workspace being published.
    cargo_home : Path
        Effective Cargo home directory.
    options : ConfigurationSearch | None, optional
        The staged context: the publishable crate's directory, the staging
        parent, and the staging exclusion patterns.

    Returns
    -------
    CargoConfiguration
        Merged credential-relevant settings in Cargo's precedence order.
    """
    return _merge_layers(
        read_configuration_layers(workspace_root, cargo_home, options=options)
    )


def effective_default_registry(
    configuration: CargoConfiguration, environ: cabc.Mapping[str, str]
) -> str:
    """Return the registry Cargo selects when no ``--registry`` is passed.

    Parameters
    ----------
    configuration : CargoConfiguration
        Merged Cargo configuration.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.

    Returns
    -------
    str
        ``CARGO_REGISTRY_DEFAULT`` when set, then ``registry.default``, then
        ``crates-io``.

    Examples
    --------
    >>> from pathlib import Path
    >>> configuration = discover_cargo_configuration(
    ...     Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
    ... )
    >>> effective_default_registry(
    ...     configuration, {"CARGO_REGISTRY_DEFAULT": "internal"}
    ... )
    'internal'
    """
    override = environ.get("CARGO_REGISTRY_DEFAULT")
    if override:
        return override
    return configuration.default_registry or DEFAULT_REGISTRY


def _merge_layers(layers: tuple[CargoConfigLayer, ...]) -> CargoConfiguration:
    """Merge configuration layers in increasing precedence order."""
    default_registry: str | None = None
    global_providers: tuple[ProviderSpec, ...] | None = None
    crates_io_provider: ProviderSpec | None = None
    crates_io_token = False
    providers: dict[str, ProviderSpec] = {}
    aliases: dict[str, ProviderSpec] = {}
    indexes: dict[str, str] = {}
    tokens: set[str] = set()
    for layer in layers:
        default_registry = _prefer(layer.default_registry, default_registry)
        crates_io_provider = _prefer(layer.crates_io_provider, crates_io_provider)
        if layer.global_providers is not None:
            previous = global_providers or ()
            global_providers = (*previous, *layer.global_providers)
        providers.update(layer.registry_providers)
        aliases.update(layer.credential_aliases)
        indexes.update(layer.registry_indexes)
        tokens.update(layer.registry_tokens)
        crates_io_token = crates_io_token or layer.crates_io_token_present
    return CargoConfiguration(
        layers=layers,
        default_registry=default_registry,
        global_providers=global_providers or None,
        crates_io_provider=crates_io_provider,
        registry_providers=providers,
        crates_io_token_present=crates_io_token,
        registry_tokens=frozenset(tokens),
        credential_aliases=aliases,
        registry_indexes=indexes,
    )


def _prefer[T](candidate: T | None, current: T | None) -> T | None:
    """Return ``candidate`` when set, otherwise ``current``."""
    return current if candidate is None else candidate


__all__ = [
    "BUILT_IN_PROVIDERS",
    "CARGO_PLAINTEXT_PROVIDER",
    "CRATES_IO_REGISTRY",
    "DEFAULT_REGISTRY",
    "CargoConfigLayer",
    "CargoConfiguration",
    "CredentialFile",
    "credential_alias_variable",
    "discover_cargo_configuration",
    "effective_default_registry",
    "provider_identifier",
    "registry_provider_variable",
    "registry_token_variable",
    "resolve_provider_chain",
]
