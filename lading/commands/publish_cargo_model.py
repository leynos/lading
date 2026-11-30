"""Value objects for Cargo configuration and credential files.

The reader keeps only the credential-relevant settings and token presence.
Token values are discarded as each file is parsed, so these types can be
logged, compared, and returned without exposing a secret.

Examples
--------
>>> FileReadStatus.MISSING.value
'missing'
"""

import dataclasses as dc
import enum
from pathlib import Path

# A provider setting is Cargo's path-and-arguments form: the executable or
# built-in provider name followed by any arguments. The array spelling keeps
# each element intact, so an argument containing spaces survives.
type ProviderSpec = tuple[str, ...]


class FileReadStatus(enum.StrEnum):
    """The outcome of reading one Cargo configuration or credentials file.

    The values are stable labels for operator-facing diagnostics; they are not
    metric labels.
    """

    MISSING = "missing"
    READ = "read"
    UNREADABLE = "unreadable"
    MALFORMED = "malformed"


@dc.dataclass(frozen=True, slots=True)
class CargoConfigLayer:
    """The credential-relevant settings one Cargo configuration file supplies.

    Attributes
    ----------
    path : Path
        Configuration file the layer was read from.
    status : FileReadStatus
        Whether the file was absent, read, unreadable, or malformed.
    default_registry : str | None
        ``registry.default`` from this file.
    global_providers : tuple[ProviderSpec, ...] | None
        ``registry.global-credential-providers`` from this file, in the order
        Cargo stores it.
    crates_io_provider : ProviderSpec | None
        ``registry.credential-provider``, which applies to crates.io.
    crates_io_token_present : bool
        Whether ``registry.token`` held a non-empty string.
    registry_providers : tuple[tuple[str, ProviderSpec], ...]
        ``(registry, provider)`` pairs from
        ``registries.<name>.credential-provider``.
    registry_tokens : frozenset[str]
        Registry names whose ``registries.<name>.token`` held a non-empty
        string.
    credential_aliases : tuple[tuple[str, ProviderSpec], ...]
        ``(name, provider)`` pairs from the ``[credential-alias]`` table.
    registry_indexes : tuple[tuple[str, str], ...]
        ``(registry, index URL)`` pairs from ``registries.<name>.index``.
        Cargo resolves a registry's credential name by this URL.
    """

    path: Path
    status: FileReadStatus
    default_registry: str | None = None
    global_providers: tuple[ProviderSpec, ...] | None = None
    crates_io_provider: ProviderSpec | None = None
    crates_io_token_present: bool = False
    registry_providers: tuple[tuple[str, ProviderSpec], ...] = ()
    registry_tokens: frozenset[str] = frozenset()
    credential_aliases: tuple[tuple[str, ProviderSpec], ...] = ()
    registry_indexes: tuple[tuple[str, str], ...] = ()


@dc.dataclass(frozen=True, slots=True)
class CredentialFile:
    """The token-presence view of one Cargo credentials file.

    Attributes
    ----------
    path : Path
        File Cargo would read, or the ``credentials.toml`` path it would use
        when neither spelling exists.
    status : FileReadStatus
        Whether the file was absent, read, unreadable, or malformed.
    crates_io_token_present : bool
        Whether ``registry.token`` held a non-empty string.
    registry_tokens : frozenset[str]
        Registry names whose ``registries.<name>.token`` held a non-empty
        string.
    """

    path: Path
    status: FileReadStatus
    crates_io_token_present: bool = False
    registry_tokens: frozenset[str] = frozenset()


__all__ = [
    "CargoConfigLayer",
    "CredentialFile",
    "FileReadStatus",
    "ProviderSpec",
]
