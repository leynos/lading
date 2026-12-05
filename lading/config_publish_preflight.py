"""Configuration records for publishing and publish pre-flight checks."""

import collections.abc as cabc
import dataclasses as dc
import functools
import re
import typing as typ

from lading import toml_coerce
from lading.config_validation import (
    _boolean,
    _string_tuple,
    validate_mapping_keys,
)
from lading.exceptions import ConfigurationError
from lading.stage_exclude_policy import StageExcludeError, normalize_stage_exclude

StripPatchesSetting = typ.Literal["all", "per-crate"] | bool

#: Paths staging omits when ``publish.stage_exclude`` is not configured.
#: ``.git`` is large, and no packaging step reads the copy: Cargo only uses a
#: checkout for provenance, which the published crate records as
#: ``.cargo_vcs_info.json`` (issue #262). ``target`` is deliberately not
#: excluded: some workspaces package artefacts from it.
DEFAULT_STAGE_EXCLUDE: typ.Final[tuple[str, ...]] = (".git",)

PUBLISH_TOML_KEYS: typ.Final[frozenset[str]] = frozenset({
    "exclude",
    "order",
    "provenance",
    "stage_exclude",
    "strip_patches",
})
PROVENANCE_TOML_KEYS: typ.Final[frozenset[str]] = frozenset({
    "require_tag",
    "tag_pattern",
    "remote",
})

DEFAULT_TAG_PATTERN = "v{version}"
DEFAULT_PROVENANCE_REMOTE = "origin"
_VERSION_PLACEHOLDER = "{version}"
# A remote *name*, not a URL or an scp-like path: the leading character cannot
# be '-' (which git would read as an option), and ':' and whitespace are absent
# so no URL scheme or userinfo can be expressed here.
_REMOTE_NAME_PATTERN: typ.Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9_][A-Za-z0-9._+/-]*$"
)
PREFLIGHT_TOML_KEYS: typ.Final[frozenset[str]] = frozenset({
    "skip",
    "test_exclude",
    "unit_tests_only",
    "aux_build",
    "compiletest_extern",
    "env",
    "stderr_tail_lines",
})


@dc.dataclass(frozen=True, slots=True)
class PublishConfig:
    """Settings for the ``publish`` command.

    Attributes
    ----------
    exclude : tuple[str, ...]
        Crate names omitted from publication.
    order : tuple[str, ...]
        Preferred ordering for publishable crates.
    stage_exclude : tuple[str, ...]
        Workspace-relative entries staging omits from the copy.
    strip_patches : StripPatchesSetting
        Strategy for removing workspace-only patch entries.
    provenance : ProvenanceConfig
        Release-provenance settings for a live publish.
    """

    exclude: tuple[str, ...] = ()
    order: tuple[str, ...] = ()
    stage_exclude: tuple[str, ...] = DEFAULT_STAGE_EXCLUDE
    strip_patches: StripPatchesSetting = "per-crate"
    provenance: ProvenanceConfig = dc.field(default_factory=lambda: ProvenanceConfig())

    @classmethod
    def from_mapping(cls, mapping: cabc.Mapping[str, typ.Any] | None) -> PublishConfig:
        """Create a :class:`PublishConfig` from a TOML table mapping.

        Parameters
        ----------
        mapping : cabc.Mapping[str, typ.Any] | None
            The parsed ``publish`` table, or ``None`` for defaults.

        Returns
        -------
        PublishConfig
            Publish settings parsed from ``mapping``, or defaults when
            ``mapping`` is ``None``.

        Raises
        ------
        ConfigurationError
            If ``mapping`` contains an unknown key or an invalid setting
            value, propagated from the shared mapping validators/coercers.

        Examples
        --------
        >>> PublishConfig.from_mapping({"order": ["a", "b"]}).order
        ('a', 'b')
        >>> PublishConfig.from_mapping(None).strip_patches
        'per-crate'
        >>> PublishConfig.from_mapping(None).stage_exclude
        ('.git',)
        >>> PublishConfig.from_mapping({"stage_exclude": []}).stage_exclude
        ()
        """  # ruff: ignore[docstring-extraneous-exception]  # propagated from the shared mapping validators
        mapping = {} if mapping is None else mapping
        validate_mapping_keys(mapping, set(PUBLISH_TOML_KEYS), "publish")
        # A present key replaces the default rather than adding to it, so an
        # explicit ``[]`` can restore the old copy-everything behaviour.
        stage_exclude = (
            DEFAULT_STAGE_EXCLUDE
            if "stage_exclude" not in mapping
            else _stage_exclude(mapping.get("stage_exclude"))
        )
        return cls(
            exclude=_string_tuple(mapping.get("exclude"), "publish.exclude"),
            order=_string_tuple(mapping.get("order"), "publish.order"),
            stage_exclude=stage_exclude,
            strip_patches=_strip_patches(mapping.get("strip_patches")),
            provenance=ProvenanceConfig.from_mapping(mapping.get("provenance")),
        )


@dc.dataclass(frozen=True, slots=True)
class ProvenanceConfig:
    """Settings for the live-publish release-provenance check.

    The check is opt-in and live-only: a dry run never contacts a remote, so an
    enabled check is reported as not applicable instead of running.

    Attributes
    ----------
    require_tag : bool
        Whether a live publish must prove its release provenance. Defaults to
        :data:`False`, which leaves the check disabled.
    tag_pattern : str
        Template for the release tag. Must contain exactly one ``{version}``
        placeholder and no other braces; defaults to ``"v{version}"``.
    remote : str
        Git remote name the release tag must exist on; defaults to
        ``"origin"``. A URL is rejected so the probe only ever addresses a
        configured remote.
    """

    require_tag: bool = False
    tag_pattern: str = DEFAULT_TAG_PATTERN
    remote: str = DEFAULT_PROVENANCE_REMOTE

    @classmethod
    def from_mapping(
        cls, mapping: cabc.Mapping[str, typ.Any] | None
    ) -> ProvenanceConfig:
        """Create a :class:`ProvenanceConfig` from a TOML table mapping.

        Parameters
        ----------
        mapping : cabc.Mapping[str, typ.Any] | None
            The parsed ``publish.provenance`` table, or ``None`` for defaults.

        Returns
        -------
        ProvenanceConfig
            Provenance settings parsed from ``mapping``, or defaults when
            ``mapping`` is ``None``.

        Raises
        ------
        ConfigurationError
            If ``mapping`` is not a table, contains an unknown key, or holds an
            invalid setting value.

        Examples
        --------
        >>> ProvenanceConfig.from_mapping({"require_tag": True}).require_tag
        True
        >>> ProvenanceConfig.from_mapping(None).tag_pattern
        'v{version}'
        >>> ProvenanceConfig.from_mapping({"remote": "upstream"}).remote
        'upstream'
        """  # ruff: ignore[docstring-extraneous-exception]  # propagated from the shared mapping validators
        table = _optional_mapping(mapping, "publish.provenance")
        table = {} if table is None else table
        validate_mapping_keys(table, set(PROVENANCE_TOML_KEYS), "publish.provenance")
        return cls(
            require_tag=_boolean(
                table.get("require_tag"), "publish.provenance.require_tag"
            ),
            tag_pattern=_tag_pattern(table.get("tag_pattern")),
            remote=_remote_name(table.get("remote")),
        )


@dc.dataclass(frozen=True, slots=True)
class CompiletestExtern:
    """Describe a compiletest extern crate override.

    Attributes
    ----------
    crate : str
        Crate name used by compiletest.
    path : str
        Filesystem path to the crate's compiled library.
    """

    crate: str
    path: str


@dc.dataclass(frozen=True, slots=True)
class PreflightConfig:
    """Settings for publish pre-flight checks.

    ``skip`` suppresses only the compilation-heavy part of the pre-flight: the
    auxiliary build commands, ``cargo check``, and ``cargo test``. The
    lockfile freshness guard always runs. The working-tree cleanliness guard is
    a separate stage that runs before the pre-flight, so skipping the
    pre-flight neither disables it nor excuses a dirty publication.

    Attributes
    ----------
    skip : bool
        Whether to omit compilation-heavy pre-flight commands.
    test_exclude : tuple[str, ...]
        Test package names excluded from pre-flight execution.
    unit_tests_only : bool
        Whether cargo test runs only unit tests.
    aux_build : tuple[tuple[str, ...], ...]
        Additional command argument vectors to run before Cargo checks.
    compiletest_externs : tuple[CompiletestExtern, ...]
        Compiletest extern overrides produced from the
        ``compiletest_extern`` mapping.
    env_overrides : tuple[tuple[str, str], ...]
        Environment name-value pairs supplied to pre-flight commands.
    stderr_tail_lines : int
        Maximum number of stderr lines retained in failure diagnostics.
    """

    skip: bool = False
    test_exclude: tuple[str, ...] = ()
    unit_tests_only: bool = False
    aux_build: tuple[tuple[str, ...], ...] = ()
    compiletest_externs: tuple[CompiletestExtern, ...] = ()
    env_overrides: tuple[tuple[str, str], ...] = ()
    stderr_tail_lines: int = 40

    @classmethod
    def from_mapping(
        cls, mapping: cabc.Mapping[str, typ.Any] | None
    ) -> PreflightConfig:
        """Create a :class:`PreflightConfig` from a TOML table mapping.

        Parameters
        ----------
        mapping : cabc.Mapping[str, typ.Any] | None
            The parsed ``preflight`` table, or ``None`` for defaults.

        Returns
        -------
        PreflightConfig
            Pre-flight settings parsed from ``mapping``, or defaults when
            ``mapping`` is ``None``.

        Raises
        ------
        ConfigurationError
            If ``mapping`` contains an unknown key or an invalid setting
            value, propagated from the shared mapping validators/coercers.

        Examples
        --------
        >>> PreflightConfig.from_mapping({"unit_tests_only": True}).unit_tests_only
        True
        >>> PreflightConfig.from_mapping(None).stderr_tail_lines
        40
        >>> PreflightConfig.from_mapping({"skip": True}).skip
        True
        """  # ruff: ignore[docstring-extraneous-exception]  # propagated from the shared mapping validators
        mapping = {} if mapping is None else mapping
        validate_mapping_keys(mapping, set(PREFLIGHT_TOML_KEYS), "preflight")
        raw_excludes = _string_tuple(
            mapping.get("test_exclude"), "preflight.test_exclude"
        )
        filtered_excludes = tuple(
            dict.fromkeys(
                trimmed for entry in raw_excludes if (trimmed := entry.strip())
            )
        )
        aux_build_commands = _string_matrix(
            mapping.get("aux_build"), "preflight.aux_build"
        )
        extern_entries = _string_mapping(
            mapping.get("compiletest_extern"), "preflight.compiletest_extern"
        )
        env_overrides = _string_mapping(mapping.get("env"), "preflight.env")
        return cls(
            skip=_boolean(mapping.get("skip"), "preflight.skip"),
            test_exclude=filtered_excludes,
            unit_tests_only=_boolean(
                mapping.get("unit_tests_only"), "preflight.unit_tests_only"
            ),
            aux_build=aux_build_commands,
            compiletest_externs=tuple(
                CompiletestExtern(crate=name, path=path)
                for name, path in extern_entries
            ),
            env_overrides=env_overrides,
            stderr_tail_lines=_non_negative_int(
                mapping.get("stderr_tail_lines"), "preflight.stderr_tail_lines", 40
            ),
        )


def _stage_exclude(value: object) -> tuple[str, ...]:
    """Normalize the ``publish.stage_exclude`` patterns.

    Returns
    -------
    tuple[str, ...]
        The configured patterns, each with one trailing slash removed.

    Raises
    ------
    ConfigurationError
        If a pattern is not a string or cannot describe a workspace path.
    """
    patterns = _string_tuple(value, "publish.stage_exclude")
    try:
        return normalize_stage_exclude(patterns)
    except StageExcludeError as exc:
        raise ConfigurationError(str(exc)) from exc


def _strip_patches(value: object) -> StripPatchesSetting:
    """Normalize the ``publish.strip_patches`` value."""
    match value:
        case None:
            return "per-crate"
        case False:
            return False
        case True:
            message = "publish.strip_patches may be 'all', 'per-crate', or false."
            raise ConfigurationError(message)
        case "all" | "per-crate":
            return typ.cast("StripPatchesSetting", value)
        case _:
            message = "publish.strip_patches must be 'all', 'per-crate', or false."
            raise ConfigurationError(message)


def _tag_pattern(value: object) -> str:
    """Return the validated ``publish.provenance.tag_pattern`` template."""
    if value is None:
        return DEFAULT_TAG_PATTERN
    pattern = _string(value, "publish.provenance.tag_pattern")
    if pattern.count(_VERSION_PLACEHOLDER) != 1:
        message = (
            "publish.provenance.tag_pattern must contain exactly one "
            f"{_VERSION_PLACEHOLDER} placeholder."
        )
        raise ConfigurationError(message)
    remainder = pattern.replace(_VERSION_PLACEHOLDER, "")
    if "{" in remainder or "}" in remainder:
        message = (
            "publish.provenance.tag_pattern must not contain braces other than "
            f"the single {_VERSION_PLACEHOLDER} placeholder."
        )
        raise ConfigurationError(message)
    return pattern


def _remote_name(value: object) -> str:
    """Return the validated ``publish.provenance.remote`` remote name."""
    if value is None:
        return DEFAULT_PROVENANCE_REMOTE
    remote = _string(value, "publish.provenance.remote")
    if not _REMOTE_NAME_PATTERN.fullmatch(remote) or ".." in remote:
        message = (
            "publish.provenance.remote must be a git remote name: it must not "
            "be empty, start with '-', or contain whitespace, ':', or '..'; "
            "configure a remote name rather than a URL or path."
        )
        raise ConfigurationError(message)
    return remote


# Coercion helpers local to publish pre-flight configuration; the shared
# implementations live in lading.toml_coerce (issue #108).
_string = functools.partial(toml_coerce.expect_string, error=ConfigurationError)
_string_matrix = functools.partial(toml_coerce.string_matrix, error=ConfigurationError)
_string_mapping = functools.partial(
    toml_coerce.string_mapping, error=ConfigurationError
)
_non_negative_int = functools.partial(
    toml_coerce.non_negative_int, error=ConfigurationError
)
_optional_mapping = functools.partial(
    toml_coerce.optional_mapping, error=ConfigurationError
)
