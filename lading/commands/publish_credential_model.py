"""Value objects for the live publish credential check.

The check resolves one outcome per target registry and records every source it
examined. The enumerations are closed because their member values are metric
labels and operator-facing text: an open label set would make the exit summary
unaggregatable, and a label carrying a registry name, path, or provider name
could leak workspace-specific data.

No type here records a token value. Token presence is a boolean, a set of
registry names, or a source identifier that never includes the secret.

Examples
--------
>>> CredentialCheckOutcome.MISSING.value
'missing'
>>> CredentialSourceKind.NONE.value
'none'
"""

import collections.abc as cabc
import dataclasses as dc
import enum
from pathlib import Path

# Dataclass fields are evaluated when the class is created, so these imports
# must stay at runtime even though Ruff sees them only in annotations.
from lading.commands.publish_cargo_config import (  # ruff: ignore[typing-only-first-party-import] - dataclass field
    CargoConfiguration,
)
from lading.commands.publish_cargo_files import (  # ruff: ignore[typing-only-first-party-import] - dataclass field
    CredentialFile,
)


class CredentialCheckOutcome(enum.StrEnum):
    """The resolved credential state for one target registry.

    The member values are metric label values and operator-facing text.
    """

    FOUND = "found"
    MISSING = "missing"
    INDETERMINATE = "indeterminate"
    PROVIDER_DEFERRED = "provider-deferred"
    NOT_APPLICABLE = "not-applicable"


class CredentialSourceKind(enum.StrEnum):
    """The kind of source that supplied, or that was checked for, a token.

    The member values are metric label values and operator-facing text.
    """

    ENVIRONMENT = "environment"
    CREDENTIALS_FILE = "credentials-file"
    CONFIGURATION = "configuration"
    PROVIDER = "provider"
    NONE = "none"


class CredentialSourceState(enum.StrEnum):
    """What one checked credential source contributed."""

    FOUND = "found"
    ABSENT = "absent"
    UNREADABLE = "unreadable"
    MALFORMED = "malformed"
    CONFIGURED = "configured"
    UNVERIFIED = "unverified"
    SHADOWED = "shadowed"


@dc.dataclass(frozen=True, slots=True)
class CredentialSourceCheck:
    """One credential source examined for a registry.

    Attributes
    ----------
    kind : CredentialSourceKind
        Category the source belongs to.
    identifier : str
        Operator-facing description, such as
        ``environment variable CARGO_REGISTRY_TOKEN`` or
        ``credentials file /home/user/.cargo/credentials.toml``. It never
        contains a token value.
    state : CredentialSourceState
        What the source contributed.
    """

    kind: CredentialSourceKind
    identifier: str
    state: CredentialSourceState


@dc.dataclass(frozen=True, slots=True)
class RegistryCredentialCheck:
    """The credential check result for one target registry.

    Attributes
    ----------
    registry : str
        Registry name Cargo would publish to, using ``crates-io`` for
        crates.io.
    outcome : CredentialCheckOutcome
        Resolved credential state.
    source : CredentialSourceKind
        Category of the source that supplied the token, or the category that
        made the result indeterminate. :attr:`CredentialSourceKind.NONE` when
        no source applies.
    cargo_home : Path
        Effective Cargo home directory, resolved against the base directory.
    cargo_home_is_relative : bool
        Whether ``CARGO_HOME`` was a relative path.
    credentials_path : Path
        Credentials file Cargo would read, or the ``credentials.toml`` path
        it would use when neither spelling exists.
    checked_sources : tuple[CredentialSourceCheck, ...]
        Every source examined, in the order Cargo consults them.
    failure_source : CredentialSourceKind | None
        Category of the source whose read failed and made the result
        indeterminate, as recorded by the resolver. :data:`None` when the
        uncertainty has another cause, such as a relative ``CARGO_HOME`` or an
        unreadable credentials file.
    crate : str | None
        Crate whose publish this result came from, or :data:`None` when no
        crate was known. A merged ``missing`` result keeps the failing crate's
        name so the error can point at the configuration that needs repair.
    sibling_successes : tuple[tuple[str, CredentialSourceKind], ...]
        ``(crate, source)`` pairs for crates that resolved this registry while
        another crate did not. Reported separately from the failure, so an
        operator can tell that only one crate needs repair and where the others
        found their token.
    """

    registry: str
    outcome: CredentialCheckOutcome
    source: CredentialSourceKind
    cargo_home: Path
    cargo_home_is_relative: bool
    credentials_path: Path
    checked_sources: tuple[CredentialSourceCheck, ...]
    failure_source: CredentialSourceKind | None = None
    crate: str | None = None
    sibling_successes: tuple[tuple[str, CredentialSourceKind], ...] = ()


@dc.dataclass(frozen=True, slots=True)
class CredentialCheckReport:
    """The credential checks for every registry a live publish targets.

    Attributes
    ----------
    checks : tuple[RegistryCredentialCheck, ...]
        One result per target registry, or one ``not-applicable`` result when
        no crate is publishable.
    registry_restrictions_inspected : bool
        Whether ``package.publish`` registry restrictions were inspected. This
        is :data:`False` when the caller supplied no workspace graph, in which
        case only the default registry was checked.
    """

    checks: tuple[RegistryCredentialCheck, ...]
    registry_restrictions_inspected: bool


@dc.dataclass(frozen=True, slots=True)
class RegistrySources:
    """The Cargo views consulted for one registry check.

    Attributes
    ----------
    registry : str
        Registry name being published to.
    configuration : CargoConfiguration
        Merged Cargo configuration.
    credentials : CredentialFile
        Parsed Cargo credentials file.
    cargo_home : Path
        Effective Cargo home directory.
    cargo_home_is_relative : bool
        Whether ``CARGO_HOME`` was a relative path.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.
    crate : str | None
        Crate whose publish this check belongs to, when one is known.
    """

    registry: str
    configuration: CargoConfiguration
    credentials: CredentialFile
    cargo_home: Path
    cargo_home_is_relative: bool
    environ: cabc.Mapping[str, str]
    crate: str | None = None


__all__ = [
    "CredentialCheckOutcome",
    "CredentialCheckReport",
    "CredentialSourceCheck",
    "CredentialSourceKind",
    "CredentialSourceState",
    "RegistryCredentialCheck",
    "RegistrySources",
]
