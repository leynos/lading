"""Adopted-README configuration for ``lading bump``.

The ``[bump.readme]`` table lives here so the root configuration module stays
within the repository's file-size guideline. :mod:`lading.config` re-exports
both names for callers and tests.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.config_validation import _string_tuple, validate_mapping_keys
from lading.exceptions import ConfigurationError

__all__ = ["BUMP_README_TOML_KEYS", "ReadmeConfig"]

BUMP_README_TOML_KEYS: typ.Final[frozenset[str]] = frozenset({"format_command"})


@dc.dataclass(frozen=True, slots=True)
class ReadmeConfig:
    """Configuration for workspace README adoption during ``bump``.

    Attributes
    ----------
    format_command : tuple[str, ...]
        Program and arguments run on each adopted README, with the path of a
        temporary copy appended. An empty tuple disables formatting.
    """

    format_command: tuple[str, ...] = ()

    @classmethod
    def from_mapping(cls, mapping: cabc.Mapping[str, typ.Any] | None) -> ReadmeConfig:
        """Create a :class:`ReadmeConfig` from a TOML table mapping.

        Parameters
        ----------
        mapping : cabc.Mapping[str, typ.Any] | None
            The parsed ``bump.readme`` table, or ``None`` for defaults.

        Returns
        -------
        ReadmeConfig
            Settings parsed from ``mapping``, or defaults when ``mapping`` is
            ``None``.

        Raises
        ------
        ConfigurationError
            If ``mapping`` has an unknown key, or ``format_command`` is not a
            non-empty array of strings that names a program.

        Examples
        --------
        >>> ReadmeConfig.from_mapping({"format_command": ["mdtablefix", "--wrap"]})
        ReadmeConfig(format_command=('mdtablefix', '--wrap'))
        >>> ReadmeConfig.from_mapping(None)
        ReadmeConfig(format_command=())
        """  # ruff: ignore[docstring-extraneous-exception]  # propagated from the shared mapping validators
        mapping = {} if mapping is None else mapping
        validate_mapping_keys(mapping, set(BUMP_README_TOML_KEYS), "bump.readme")
        if "format_command" not in mapping:
            return cls()
        return cls(format_command=_command(mapping["format_command"]))


def _command(value: object) -> tuple[str, ...]:
    """Return ``value`` as a program and its arguments.

    A bare string is refused: no shell splits it, so the whole string would be
    looked up as the program's name.

    Returns
    -------
    tuple[str, ...]
        The validated command.

    Raises
    ------
    ConfigurationError
        If ``value`` is not a non-empty array of strings naming a program.
    """
    field_name = "bump.readme.format_command"
    command = () if isinstance(value, str) else _string_tuple(value, field_name)
    if not command or not command[0].strip():
        message = f"{field_name} must be a non-empty array that starts with a program."
        raise ConfigurationError(message)
    return command
