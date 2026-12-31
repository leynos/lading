r"""Find the registry Cargo will publish to by default.

``lading publish --expect-digests`` can only compare against crates.io, so it
must refuse a run whose effective default registry is anything else. Cargo
decides that default from its environment and configuration files; this module
follows the documented order so the refusal comes before anything is staged,
rather than leaving ``--registry crates-io`` to override the configuration
silently:

1. the ``CARGO_REGISTRY_DEFAULT`` environment variable;
2. ``.cargo/config`` or ``.cargo/config.toml`` in the directory Cargo runs in,
   then in each ancestor, nearest first. When a directory has both, Cargo uses
   only the extensionless ``config`` (checked against Cargo 1.100, which also
   warns about it), so this does too;
3. ``config.toml`` (or ``config``) in the Cargo home directory.

Publication runs from each crate's own directory, so the search starts from each
publishable crate's root as well as the workspace root: a member's own
``.cargo/config.toml`` can set a default.

The environment value, the Cargo home and the registry token values are carried
in a :class:`CargoEnvironment` that the command-line entry point resolves once.
A filesystem adapter reads configuration defaults from the supplied paths.
The selection policy works on those values in precedence order.

Examples
--------
>>> effective_default_registry(None, (None, "internal", "crates-io"))
'internal'
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands.publish_digest_mode import DigestMode
from lading.commands.publish_errors import ExpectedDigestsError

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.runtime.redacting_runner import CargoCredentialHomes


@dc.dataclass(frozen=True, slots=True)
class CargoEnvironment:
    """The Cargo environment a digest-checked publish was resolved against.

    Resolved by the caller (the command-line entry point reads the process
    environment and Cargo home) so that lading's own modules never read ambient
    state. A caller using ``--expect-digests`` must supply one: ``None`` means
    "not resolved", which is different from a resolved environment that names no
    alternate default.

    Attributes
    ----------
    default_registry : str | None
        The value of ``CARGO_REGISTRY_DEFAULT``, or ``None`` when unset.
    cargo_home : Path | None
        Cargo's home directory, or ``None`` when it has none to search.
    secrets : tuple[str, ...]
        Registry credential values to hide from subprocess output.
    credential_homes : CargoCredentialHomes | None
        Credential lookup rules for commands with their own environments.
    """

    default_registry: str | None
    cargo_home: Path | None
    secrets: tuple[str, ...] = dc.field(default=(), repr=False)
    credential_homes: CargoCredentialHomes | None = None

    @property
    def command_home(self) -> CargoCredentialHomes | Path | None:
        """The lookup rules when available, otherwise the Cargo home."""
        return self.credential_homes or self.cargo_home


def effective_default_registry(
    env_default: str | None, configured: cabc.Iterable[str | None]
) -> str | None:
    """Select the environment default or the first non-empty configured default.

    Returns
    -------
    str | None
        The selected registry, or ``None`` to use Cargo's default.

    Examples
    --------
    >>> effective_default_registry(None, (None, "local", "fallback"))
    'local'
    >>> effective_default_registry("crates-io", ("local",))
    'crates-io'
    """
    return env_default or next(filter(None, configured), None)


@dc.dataclass(frozen=True, slots=True)
class RegistryDefault:
    """The resolved registry and location label for one Cargo invocation."""

    location: str
    registry: str | None


def refuse_alternate_default_at(
    defaults: cabc.Iterable[RegistryDefault],
    *,
    mode: DigestMode = DigestMode.CHECKING,
) -> None:
    """Refuse the first resolved default that names another registry.

    Parameters
    ----------
    defaults : Iterable[RegistryDefault]
        Resolved registry names and their location labels.
    mode : DigestMode
        What the refused run was doing.

    Raises
    ------
    ExpectedDigestsError
        If a supplied default names an unsupported registry.
    """
    for default in defaults:
        if default.registry not in {None, "", "crates-io"}:
            message = (
                f"{mode.flag} supports crates.io only, but the default "
                f"registry for {default.location} is {default.registry!r}. Remove the "
                "`[registry] default` setting or CARGO_REGISTRY_DEFAULT, or drop "
                f"`{mode.flag}`"
            )
            raise ExpectedDigestsError(message)
