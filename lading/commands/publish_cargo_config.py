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
- A registry-specific ``credential-provider`` replaces
  ``registry.global-credential-providers``; otherwise the global list is tried
  from its end, and an absent or empty list means ``cargo:token``.
- ``[credential-alias]`` entries are resolved once before a provider is used.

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

CRATES_IO_REGISTRY = "crates-io"
DEFAULT_REGISTRY = CRATES_IO_REGISTRY
CARGO_PLAINTEXT_PROVIDER = "cargo:token"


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
    """

    layers: tuple[CargoConfigLayer, ...]
    default_registry: str | None
    global_providers: tuple[ProviderSpec, ...] | None
    crates_io_provider: ProviderSpec | None
    registry_providers: cabc.Mapping[str, ProviderSpec]
    crates_io_token_present: bool
    registry_tokens: frozenset[str]
    credential_aliases: cabc.Mapping[str, ProviderSpec]


def registry_token_variable(registry: str) -> str:
    """Return the environment variable that supplies ``registry``'s token.

    Parameters
    ----------
    registry : str
        Registry name, using ``crates-io`` for crates.io.

    Returns
    -------
    str
        ``CARGO_REGISTRY_TOKEN`` for crates.io, otherwise
        ``CARGO_REGISTRIES_<NORMALIZED>_TOKEN``.

    Examples
    --------
    >>> registry_token_variable("crates-io")
    'CARGO_REGISTRY_TOKEN'
    >>> registry_token_variable("my-registry")
    'CARGO_REGISTRIES_MY_REGISTRY_TOKEN'
    """
    if registry == CRATES_IO_REGISTRY:
        return "CARGO_REGISTRY_TOKEN"
    return f"CARGO_REGISTRIES_{_normalize_registry_name(registry)}_TOKEN"


def registry_provider_variable(registry: str) -> str:
    """Return the environment variable that selects ``registry``'s provider.

    Parameters
    ----------
    registry : str
        Registry name, using ``crates-io`` for crates.io.

    Returns
    -------
    str
        ``CARGO_REGISTRY_CREDENTIAL_PROVIDER`` for crates.io, otherwise
        ``CARGO_REGISTRIES_<NORMALIZED>_CREDENTIAL_PROVIDER``.

    Examples
    --------
    >>> registry_provider_variable("crates-io")
    'CARGO_REGISTRY_CREDENTIAL_PROVIDER'
    >>> registry_provider_variable("My.Registry")
    'CARGO_REGISTRIES_MY_REGISTRY_CREDENTIAL_PROVIDER'
    """
    # Both Cargo variable names share the registry prefix and differ only in
    # the trailing kind, so derive the provider name from the token name.
    token_variable = registry_token_variable(registry)
    return f"{token_variable.removesuffix('TOKEN')}CREDENTIAL_PROVIDER"


def provider_identifier(provider: ProviderSpec) -> str:
    """Return the executable or built-in name part of a provider setting.

    Parameters
    ----------
    provider : ProviderSpec
        Provider setting as path-and-argument tokens.

    Returns
    -------
    str
        The first whitespace-separated token, or the whole setting when it is
        empty.

    Examples
    --------
    >>> provider_identifier(("cargo-credential-1password", "--account", "example"))
    'cargo-credential-1password'
    """
    return provider[0] if provider else ""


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


def resolve_provider_chain(
    registry: str,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> tuple[ProviderSpec, ...]:
    """Return the credential providers Cargo would try, in precedence order.

    Parameters
    ----------
    registry : str
        Registry name being published to.
    configuration : CargoConfiguration
        Merged Cargo configuration.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.

    Returns
    -------
    tuple[ProviderSpec, ...]
        Provider settings with aliases resolved, highest precedence first. A
        registry-specific provider is the sole entry. An absent or empty
        global list becomes ``(("cargo:token",),)``.

    Examples
    --------
    >>> from pathlib import Path
    >>> configuration = discover_cargo_configuration(
    ...     Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
    ... )
    >>> resolve_provider_chain("crates-io", configuration, {})
    (('cargo:token',),)
    """
    provider = _registry_provider(registry, configuration, environ)
    if provider is not None:
        return (_resolve_alias(provider, configuration),)
    configured = _global_providers(configuration, environ)
    if configured is None:
        return ((CARGO_PLAINTEXT_PROVIDER,),)
    return tuple(_resolve_alias(entry, configuration) for entry in reversed(configured))


def _normalize_registry_name(registry: str) -> str:
    """Return ``registry`` as Cargo spells it inside an environment variable."""
    return registry.upper().replace("-", "_").replace(".", "_")


def _registry_provider(
    registry: str,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> ProviderSpec | None:
    """Return the registry-specific provider setting, if one applies."""
    override = environ.get(registry_provider_variable(registry))
    if override:
        parts = tuple(override.split())
        return parts or None
    if registry == CRATES_IO_REGISTRY:
        return configuration.crates_io_provider
    return configuration.registry_providers.get(registry)


def _global_providers(
    configuration: CargoConfiguration, environ: cabc.Mapping[str, str]
) -> tuple[ProviderSpec, ...] | None:
    """Return the global provider list with environment entries appended.

    Cargo joins the configured array with the environment value, placing the
    higher-precedence environment entries later, rather than replacing the
    file-configured list.

    Returns
    -------
    tuple[ProviderSpec, ...] | None
        The merged provider list, or :data:`None` when neither source defines
        a non-empty list.
    """
    file_providers = configuration.global_providers or ()
    override = environ.get("CARGO_REGISTRY_GLOBAL_CREDENTIAL_PROVIDERS")
    if override is None:
        return file_providers or None
    environment_providers = tuple(
        parts for entry in override.split() if (parts := tuple(entry.split()))
    )
    return (*file_providers, *environment_providers) or None


def _resolve_alias(
    provider: ProviderSpec, configuration: CargoConfiguration
) -> ProviderSpec:
    """Replace a bare alias name with the provider it names."""
    if len(provider) != 1:
        return provider
    return configuration.credential_aliases.get(provider[0], provider)


def _merge_layers(layers: tuple[CargoConfigLayer, ...]) -> CargoConfiguration:
    """Merge configuration layers in increasing precedence order."""
    default_registry: str | None = None
    global_providers: tuple[ProviderSpec, ...] | None = None
    crates_io_provider: ProviderSpec | None = None
    crates_io_token = False
    providers: dict[str, ProviderSpec] = {}
    aliases: dict[str, ProviderSpec] = {}
    tokens: set[str] = set()
    for layer in layers:
        default_registry = _prefer(layer.default_registry, default_registry)
        crates_io_provider = _prefer(layer.crates_io_provider, crates_io_provider)
        if layer.global_providers is not None:
            previous = global_providers or ()
            global_providers = (*previous, *layer.global_providers)
        providers.update(layer.registry_providers)
        aliases.update(layer.credential_aliases)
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
    )


def _prefer[T](candidate: T | None, current: T | None) -> T | None:
    """Return ``candidate`` when set, otherwise ``current``."""
    return current if candidate is None else candidate


__all__ = [
    "CARGO_PLAINTEXT_PROVIDER",
    "CRATES_IO_REGISTRY",
    "DEFAULT_REGISTRY",
    "CargoConfigLayer",
    "CargoConfiguration",
    "CredentialFile",
    "discover_cargo_configuration",
    "effective_default_registry",
    "provider_identifier",
    "registry_provider_variable",
    "registry_token_variable",
    "resolve_provider_chain",
]
