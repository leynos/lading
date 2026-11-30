"""Resolve the credential provider chain Cargo would try for a registry.

This module owns Cargo's provider precedence and its environment-variable
naming rules:

- A registry-specific ``credential-provider`` replaces
  ``registry.global-credential-providers``; otherwise the global list is tried
  from its end, and an absent or empty list means ``cargo:token``.
- Environment entries are appended after file-configured global entries, and
  ``CARGO_REGISTRY_DEFAULT`` outranks ``registry.default``.
- ``[credential-alias]`` entries are resolved once. A
  ``CARGO_CREDENTIAL_ALIAS_<NAME>`` value overrides the file entry, and a name
  in :data:`BUILT_IN_PROVIDERS` is never aliased because Cargo keeps the
  built-in provider.

The module never retains a token value: every query returns a boolean or a
provider identifier.

Examples
--------
>>> provider_identifier(("cargo-credential-1password", "--account", "example"))
'cargo-credential-1password'
>>> registry_token_variable("crates-io")
'CARGO_REGISTRY_TOKEN'
"""

import collections.abc as cabc
import typing as typ

if typ.TYPE_CHECKING:
    from lading.commands.publish_cargo_config import CargoConfiguration
    from lading.commands.publish_cargo_files import ProviderSpec

_GITHUB_HOST = "github.com"
CRATES_IO_REGISTRY = "crates-io"
DEFAULT_REGISTRY = CRATES_IO_REGISTRY
CARGO_PLAINTEXT_PROVIDER = "cargo:token"
# Cargo's ``BUILT_IN_PROVIDERS`` list. A ``[credential-alias]`` entry whose name
# is one of these is ignored with a warning: Cargo keeps the built-in provider
# rather than following the alias.
BUILT_IN_PROVIDERS: frozenset[str] = frozenset({
    "cargo:token",
    "cargo:paseto",
    "cargo:token-from-stdout",
    "cargo:wincred",
    "cargo:macos-keychain",
    "cargo:libsecret",
})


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
    return _registry_variable(registry, "TOKEN")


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


def registry_name_variable(name: str) -> str:
    """Return the environment variable that sets a registry's index URL.

    Parameters
    ----------
    name : str
        Registry name.

    Returns
    -------
    str
        Cargo's ``CARGO_REGISTRIES_<NAME>_INDEX`` spelling.

    Examples
    --------
    >>> registry_name_variable("my-registry")
    'CARGO_REGISTRIES_MY_REGISTRY_INDEX'
    """
    return _registry_variable(name, "INDEX")


def effective_registry_name(
    registry: str,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> str:
    """Return the name Cargo resolves the registry's credentials under.

    Cargo knows a publication target's index URL but not necessarily its name,
    so it discovers the name by matching that URL against
    ``registries.<name>.index`` and ``CARGO_REGISTRIES_<NAME>_INDEX`` before
    reading a token or provider; the environment is searched first. This is how
    a token set under one name authenticates a target published under another
    name for the same index.

    Parameters
    ----------
    registry : str
        Registry name the publication targets.
    configuration : CargoConfiguration
        Merged Cargo configuration.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.

    Returns
    -------
    str
        The resolved name. ``registry`` is returned unchanged when its index
        URL is unknown, when no other name shares it, or when the names are
        ambiguous: Cargo rejects an ambiguous index, and guessing one of its
        names could report a token Cargo will not read.

    Examples
    --------
    >>> from pathlib import Path
    >>> from lading.commands.publish_cargo_config import (
    ...     discover_cargo_configuration,
    ... )
    >>> configuration = discover_cargo_configuration(
    ...     Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
    ... )
    >>> effective_registry_name("crates-io", configuration, {})
    'crates-io'
    """
    if registry == CRATES_IO_REGISTRY:
        return registry
    index = _registry_index(registry, configuration, environ)
    if index is None:
        return registry
    names = _names_for_index(index, configuration, environ)
    if len(names) == 1:
        return names[0]
    # An ambiguous index is a Cargo error; an unknown one means this module
    # cannot see the URL. In both cases the publication name is the safest
    # answer, because it never invents a token source.
    return registry


def _registry_index(
    registry: str,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> str | None:
    """Return the publication target's index URL, when it is configured."""
    override = environ.get(registry_name_variable(registry))
    if override:
        return override.strip() or None
    configured = configuration.registry_indexes.get(registry)
    return configured.strip() if configured else None


def _names_for_index(
    index: str,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> tuple[str, ...]:
    """Return the sorted names whose index URL matches ``index``.

    Environment entries take precedence: Cargo only consults configuration
    when no environment entry matches.

    Returns
    -------
    tuple[str, ...]
        Matching names, sorted. Empty when no configured name shares the URL.
    """
    wanted = _normalized_index(index)
    environment_names = tuple(
        sorted(
            name.lower()
            for name, value in _environment_index_entries(environ)
            if _normalized_index(value) == wanted
        )
    )
    if environment_names:
        return environment_names
    return tuple(
        sorted(
            name
            for name, url in configuration.registry_indexes.items()
            if _normalized_index(url) == wanted
        )
    )


def _environment_index_entries(
    environ: cabc.Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    """Return ``(name, index URL)`` pairs defined by ``..._INDEX`` variables.

    The original key and value are kept together so a matching value does not
    have to be looked up again under a reconstructed variable name; a
    lower-case spelling in the environment would not be found that way. Cargo
    strips only the ``CARGO_REGISTRIES_`` prefix and ``_INDEX`` suffix, so no
    name is excluded here.

    Returns
    -------
    tuple[tuple[str, str], ...]
        Pairs in environment order, with the name exactly as spelled.
    """
    prefix = "CARGO_REGISTRIES_"
    suffix = "_INDEX"
    entries: list[tuple[str, str]] = []
    for key, value in environ.items():
        if key.startswith(prefix) and key.endswith(suffix):
            name = key[len(prefix) : -len(suffix)]
            if name:
                entries.append((name, value))
    return tuple(entries)


def _normalized_index(url: str) -> str:
    """Return ``url`` in the form Cargo compares registry indexes in.

    Cargo canonicalizes a registry URL before comparing it. A URL's scheme and
    host are case-insensitive, but its path is not, so ``/index`` and
    ``/Index`` name different registries. Cargo makes one exception: for
    ``github.com`` it lower-cases the whole URL, because GitHub treats the two
    spellings alike. This mirrors that, and also drops the trailing slash
    Cargo pops.

    Returns
    -------
    str
        The comparison form of ``url``.
    """
    stripped = url.strip()
    if "://" not in stripped:
        return stripped.rstrip("/")
    scheme, rest = stripped.split("://", 1)
    authority, _, path = rest.partition("/")
    normalized = f"{scheme.lower()}://{authority.lower()}/{path}".rstrip("/")
    if authority.lower() == _GITHUB_HOST:
        # GitHub is case-insensitive, so Cargo folds its paths too.
        return normalized.lower()
    return normalized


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


def credential_alias_variable(name: str) -> str:
    """Return the environment variable that overrides ``[credential-alias]``.

    Parameters
    ----------
    name : str
        Alias name as written in the ``[credential-alias]`` table.

    Returns
    -------
    str
        Cargo's ``CARGO_CREDENTIAL_ALIAS_<NAME>`` spelling, with hyphens and
        dots replaced by underscores and the name upper-cased.

    Examples
    --------
    >>> credential_alias_variable("my-alias")
    'CARGO_CREDENTIAL_ALIAS_MY_ALIAS'
    """
    return _registry_scoped_variable("CARGO_CREDENTIAL_ALIAS", name)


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
    >>> from lading.commands.publish_cargo_config import (
    ...     discover_cargo_configuration,
    ... )
    >>> configuration = discover_cargo_configuration(
    ...     Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
    ... )
    >>> resolve_provider_chain("crates-io", configuration, {})
    (('cargo:token',),)
    """
    provider = _registry_provider(registry, configuration, environ)
    if provider is not None:
        return (_resolve_alias(provider, configuration, environ),)
    configured = _global_providers(configuration, environ)
    if configured is None:
        return ((CARGO_PLAINTEXT_PROVIDER,),)
    return tuple(
        _resolve_alias(entry, configuration, environ) for entry in reversed(configured)
    )


def _registry_variable(name: str, kind: str) -> str:
    """Return a ``CARGO_REGISTRIES_<NAME>_<KIND>`` variable name.

    Returns
    -------
    str
        The variable name Cargo reads for ``name``.
    """
    return _registry_scoped_variable("CARGO_REGISTRIES", name, kind)


def _registry_scoped_variable(prefix: str, name: str, kind: str = "") -> str:
    """Return ``<PREFIX>_<NAME>[_<KIND>]`` with Cargo's spelling of ``name``.

    Returns
    -------
    str
        The variable name, with an empty ``kind`` contributing no suffix.
    """
    parts = [prefix, _environment_name(name), kind]
    return "_".join(part for part in parts if part)


def _environment_name(name: str) -> str:
    """Return a configuration name as Cargo spells it in an environment variable.

    Cargo upper-cases each key part and replaces hyphens and dots with
    underscores, which both ``CARGO_REGISTRIES_<NAME>_TOKEN`` and
    ``CARGO_CREDENTIAL_ALIAS_<NAME>`` rely on.

    Returns
    -------
    str
        The normalised name.
    """
    return name.upper().replace("-", "_").replace(".", "_")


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
    provider: ProviderSpec,
    configuration: CargoConfiguration,
    environ: cabc.Mapping[str, str],
) -> ProviderSpec:
    """Replace a bare alias name with the provider Cargo would use.

    Cargo reads the alias through its configuration system, so an environment
    override wins over the file. A name in :data:`BUILT_IN_PROVIDERS` is never
    aliased: Cargo keeps the built-in provider and warns that the alias would
    shadow it.

    Returns
    -------
    ProviderSpec
        The aliased provider, or ``provider`` unchanged when it carries
        arguments, names a built-in provider, or has no alias.
    """
    if len(provider) != 1 or provider[0] in BUILT_IN_PROVIDERS:
        return provider
    name = provider[0]
    override = environ.get(credential_alias_variable(name))
    if override is not None:
        parts = tuple(override.split())
        return parts or provider
    return configuration.credential_aliases.get(name, provider)


__all__ = [
    "BUILT_IN_PROVIDERS",
    "CARGO_PLAINTEXT_PROVIDER",
    "CRATES_IO_REGISTRY",
    "DEFAULT_REGISTRY",
    "credential_alias_variable",
    "effective_registry_name",
    "provider_identifier",
    "registry_name_variable",
    "registry_provider_variable",
    "registry_token_variable",
    "resolve_provider_chain",
]
