"""Parse Cargo configuration and credential files without retaining tokens.

Token values are discarded while parsing: every result records presence only.
The helpers here are shared by the discovery layer and the token-presence
queries.

Examples
--------
>>> from lading.commands.publish_cargo_parse import provider_tokens
>>> provider_tokens(["cargo:libsecret", "--account", "example"])
('cargo:libsecret', '--account', 'example')
"""

import collections.abc as cabc
import tomllib
import typing as typ
from pathlib import Path

from lading.commands import publish_cargo_model as model


def parse_config_file(path: Path) -> model.CargoConfigLayer:
    """Return the credential-relevant settings parsed from ``path``."""
    status, document = read_document(path)
    if document is None:
        return model.CargoConfigLayer(path=path, status=status)
    return extract_layer(path, document)


def build_credential_file(
    path: Path, status: model.FileReadStatus, document: cabc.Mapping[str, typ.Any]
) -> model.CredentialFile:
    """Return the token-presence view of a parsed credentials file."""
    registry = table(document.get("registry"))
    registries = table(document.get("registries"))
    # Cargo moves a legacy top-level ``token`` into ``registry.token`` only
    # when the file has no ``registry`` table at all.
    crates_io_token_present = (
        has_non_empty_token(registry)
        if "registry" in document
        else has_non_empty_token(document)
    )
    return model.CredentialFile(
        path=path,
        status=status,
        crates_io_token_present=crates_io_token_present,
        registry_tokens=registry_token_names(registries),
    )


def extract_layer(
    path: Path, document: cabc.Mapping[str, typ.Any]
) -> model.CargoConfigLayer:
    """Return the credential-relevant settings from a parsed configuration."""
    registry = table(document.get("registry"))
    registries = table(document.get("registries"))
    aliases = table(document.get("credential-alias"))
    return model.CargoConfigLayer(
        path=path,
        status=model.FileReadStatus.READ,
        default_registry=string(registry.get("default")),
        global_providers=provider_sequence(registry.get("global-credential-providers")),
        crates_io_provider=provider_tokens(registry.get("credential-provider")),
        crates_io_token_present=has_non_empty_token(registry),
        registry_providers=provider_pairs(registries),
        registry_tokens=registry_token_names(registries),
        credential_aliases=alias_pairs(aliases),
        registry_indexes=index_pairs(registries),
    )


def read_document(
    path: Path,
) -> tuple[model.FileReadStatus, cabc.Mapping[str, typ.Any] | None]:
    """Return the read status and parsed document for one TOML file.

    Parameters
    ----------
    path : Path
        Configuration or credentials file to read.

    Returns
    -------
    tuple[model.FileReadStatus, cabc.Mapping[str, typ.Any] | None]
        The status and the parsed document. ``MISSING`` means the file does not
        exist, ``UNREADABLE`` means its status or contents could not be read,
        and ``MALFORMED`` means it is not valid UTF-8 or not valid TOML. The
        document is :data:`None` for every status except ``READ``, so a caller
        cannot mistake a failed read for an empty configuration.

    Examples
    --------
    >>> from pathlib import Path
    >>> read_document(Path("/nonexistent/config.toml"))[0].value
    'missing'
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return model.FileReadStatus.MISSING, None
    except OSError:
        return model.FileReadStatus.UNREADABLE, None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return model.FileReadStatus.MALFORMED, None
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return model.FileReadStatus.MALFORMED, None
    return model.FileReadStatus.READ, document


def provider_tokens(value: object) -> model.ProviderSpec | None:
    """Return a provider setting as path-and-argument tokens.

    Parameters
    ----------
    value : object
        Raw TOML value. A string is split on whitespace; a list keeps its
        string items and drops anything else.

    Returns
    -------
    model.ProviderSpec | None
        The non-empty token tuple, or :data:`None` when the value is another
        type or yields no tokens. An unsupported representation is treated as
        absent rather than raising, so one malformed entry cannot fail the
        whole check.

    Examples
    --------
    >>> provider_tokens("cargo:libsecret --account example")
    ('cargo:libsecret', '--account', 'example')
    >>> provider_tokens(7) is None
    True
    """
    match value:
        case str():
            parts = tuple(value.split())
        case list():
            parts = tuple(item for item in value if isinstance(item, str))
        case _:
            return None
    return parts or None


def provider_sequence(value: object) -> tuple[model.ProviderSpec, ...] | None:
    """Return a global provider list as path-and-argument tokens per entry.

    Parameters
    ----------
    value : object
        Raw TOML value for ``registry.global-credential-providers``.

    Returns
    -------
    tuple[model.ProviderSpec, ...] | None
        One token tuple per recognised entry, in declaration order, or
        :data:`None` when the value is not a list or holds no recognised
        entry. Entries :func:`provider_tokens` cannot read are skipped.

    Examples
    --------
    >>> provider_sequence(["cargo:token", ["cargo:libsecret", "--account", "a"]])
    (('cargo:token',), ('cargo:libsecret', '--account', 'a'))
    >>> provider_sequence("cargo:token") is None
    True
    """
    if not isinstance(value, list):
        return None
    providers = tuple(
        parsed for item in value if (parsed := provider_tokens(item)) is not None
    )
    return providers or None


def provider_pairs(
    registries: cabc.Mapping[str, typ.Any],
) -> tuple[tuple[str, model.ProviderSpec], ...]:
    """Return ``(registry, provider)`` pairs declared in ``registries``."""
    pairs: list[tuple[str, model.ProviderSpec]] = []
    for name, entry in registries.items():
        provider = provider_tokens(table(entry).get("credential-provider"))
        if provider is not None:
            pairs.append((name, provider))
    return tuple(pairs)


def alias_pairs(
    aliases: cabc.Mapping[str, typ.Any],
) -> tuple[tuple[str, model.ProviderSpec], ...]:
    """Return ``(name, provider)`` pairs from the credential-alias table."""
    return tuple(
        (name, alias)
        for name, value in aliases.items()
        if (alias := provider_tokens(value)) is not None
    )


def index_pairs(
    registries: cabc.Mapping[str, typ.Any],
) -> tuple[tuple[str, str], ...]:
    """Return ``(registry, index URL)`` pairs declared in ``registries``.

    Parameters
    ----------
    registries : cabc.Mapping[str, typ.Any]
        ``[registries]`` table of a Cargo configuration file.

    Returns
    -------
    tuple[tuple[str, str], ...]
        One pair per registry with a non-empty ``index`` string, in
        declaration order. Cargo resolves a registry's credential name by
        matching this URL, so the pairing must be preserved exactly.
    """
    pairs: list[tuple[str, str]] = []
    for name, entry in registries.items():
        index = string(table(entry).get("index"))
        if index is not None and index.strip():
            pairs.append((name, index))
    return tuple(pairs)


def registry_token_names(
    registries: cabc.Mapping[str, typ.Any],
) -> frozenset[str]:
    """Return the registry names whose table records a non-empty token."""
    return frozenset(
        name for name, entry in registries.items() if has_non_empty_token(table(entry))
    )


def table(value: object) -> cabc.Mapping[str, typ.Any]:
    """Return ``value`` as a mapping, or an empty mapping."""
    if isinstance(value, cabc.Mapping):
        return typ.cast("cabc.Mapping[str, typ.Any]", value)
    return {}


def string(value: object) -> str | None:
    """Return ``value`` when it is a string, otherwise ``None``."""
    return value if isinstance(value, str) else None


def is_non_empty_string(value: object) -> bool:
    """Return whether ``value`` is a string with non-whitespace content."""
    return isinstance(value, str) and bool(value.strip())


def has_non_empty_token(table_value: cabc.Mapping[str, typ.Any]) -> bool:
    """Return whether ``table_value`` records a non-empty ``token`` value."""
    return is_non_empty_string(table_value.get("token"))


__all__ = [
    "alias_pairs",
    "build_credential_file",
    "extract_layer",
    "has_non_empty_token",
    "index_pairs",
    "is_non_empty_string",
    "parse_config_file",
    "provider_pairs",
    "provider_sequence",
    "provider_tokens",
    "read_document",
    "registry_token_names",
    "string",
    "table",
]
