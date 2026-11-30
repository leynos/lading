"""Documentation-update configuration for ``lading bump``.

The ``[bump.documentation]`` table lives here so the root configuration module
stays within the repository's file-size guideline. :mod:`lading.config`
re-exports both names for callers and tests.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.config_validation import (
    _string_tuple,
    validate_mapping_keys,
)
from lading.config_validation import (
    command_languages as parse_command_languages,
)

__all__ = ["BUMP_DOCUMENTATION_TOML_KEYS", "DocumentationConfig"]

BUMP_DOCUMENTATION_TOML_KEYS: typ.Final[frozenset[str]] = frozenset({
    "command_languages",
    "exclude",
    "globs",
})


@dc.dataclass(frozen=True, slots=True)
class DocumentationConfig:
    """Configuration for documentation updates triggered by ``bump``.

    Attributes
    ----------
    globs : tuple[str, ...]
        Glob patterns for Markdown files whose TOML fences are rewritten.
    command_languages : tuple[str, ...]
        Fence languages whose Cargo install commands are rewritten in
        addition to the always-scanned TOML fences.
    exclude : tuple[str, ...]
        Glob patterns subtracted from the files selected by ``globs``. An
        excluded file is never read or rewritten.
    """

    globs: tuple[str, ...] = ()
    command_languages: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    @classmethod
    def from_mapping(
        cls, mapping: cabc.Mapping[str, typ.Any] | None
    ) -> DocumentationConfig:
        """Create a :class:`DocumentationConfig` from a TOML table mapping.

        Parameters
        ----------
        mapping : cabc.Mapping[str, typ.Any] | None
            The parsed ``bump.documentation`` table, or ``None`` for defaults.

        Returns
        -------
        DocumentationConfig
            Documentation settings parsed from ``mapping``, or defaults when
            ``mapping`` is ``None``.

        Raises
        ------
        ConfigurationError
            If ``mapping`` contains an unknown key or an invalid setting
            value, propagated from the shared mapping validators/coercers.

        Examples
        --------
        >>> DocumentationConfig.from_mapping({"globs": ["docs/*.md"]})
        DocumentationConfig(globs=('docs/*.md',), command_languages=(), exclude=())
        >>> DocumentationConfig.from_mapping(
        ...     {"command_languages": ["Console", "sh", "console"]}
        ... )
        DocumentationConfig(globs=(), command_languages=('console', 'sh'), exclude=())
        >>> DocumentationConfig.from_mapping(
        ...     {"exclude": ["docs/archive/**"]}
        ... ).exclude
        ('docs/archive/**',)
        >>> DocumentationConfig.from_mapping(None)
        DocumentationConfig(globs=(), command_languages=(), exclude=())
        """  # ruff: ignore[docstring-extraneous-exception]  # propagated from the shared mapping validators
        mapping = {} if mapping is None else mapping
        validate_mapping_keys(
            mapping, set(BUMP_DOCUMENTATION_TOML_KEYS), "bump.documentation"
        )
        return cls(
            globs=_string_tuple(mapping.get("globs"), "bump.documentation.globs"),
            command_languages=parse_command_languages(
                mapping.get("command_languages"),
                "bump.documentation.command_languages",
            ),
            exclude=_string_tuple(
                mapping.get("exclude"), "bump.documentation.exclude"
            ),
        )
