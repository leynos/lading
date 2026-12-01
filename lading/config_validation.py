"""Share TOML coercion and validation across configuration records.

The private coercers bind shared TOML conversions to
:class:`lading.exceptions.ConfigurationError` for :mod:`lading.config` and
:mod:`lading.config_publish_preflight`. :func:`validate_mapping_keys` serves
those parsers and :mod:`lading.config_manifest_rewrites`; :func:`validate_segments`
validates literal selectors in the rewrite schema. Validation errors retain
the relevant field path.
"""

import collections.abc as cabc
import functools
import typing as typ

from lading import toml_coerce
from lading.exceptions import ConfigurationError

_boolean = functools.partial(toml_coerce.boolean, error=ConfigurationError)
_optional_mapping = functools.partial(
    toml_coerce.optional_mapping, error=ConfigurationError
)
_string_tuple = functools.partial(toml_coerce.string_tuple, error=ConfigurationError)


def command_languages(value: object, field_name: str) -> tuple[str, ...]:
    """Return validated, normalized fence-language identifiers.

    Documentation command rewriting scans only fences whose language the user
    lists. A language is an info-string word, so a blank entry, an entry with
    whitespace or a backtick, or a repeated spelling cannot match a fence
    reliably. TOML fences already have their own rewriter, so naming ``toml``
    is rejected rather than silently applying the command pass twice.

    Parameters
    ----------
    value : object
        Configured value: ``None``, a bare string, or a sequence of strings.
    field_name : str
        Configuration path used in error messages.

    Returns
    -------
    tuple[str, ...]
        Lower-cased, de-duplicated languages in first-seen order.

    Raises
    ------
    ConfigurationError
        If an entry is not a string, is blank, contains whitespace or a
        backtick, or names ``toml``.

    Examples
    --------
    >>> command_languages(["Console", "sh", "console"], "languages")
    ('console', 'sh')
    >>> command_languages(None, "languages")
    ()
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by _normalized_language
    entries = _string_tuple(value, field_name)
    normalized: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        language = _normalized_language(entry, f"{field_name}[{index}]")
        if language in seen:
            continue
        seen.add(language)
        normalized.append(language)
    return tuple(normalized)


def _normalized_language(entry: str, location: str) -> str:
    """Return ``entry`` lower-cased after validating it as a fence language."""
    _validate_language(entry, location)
    return entry.lower()


_LANGUAGE_RULES: typ.Final[tuple[tuple[cabc.Callable[[str], bool], str], ...]] = (
    (lambda entry: not entry.strip(), "must be non-blank."),
    (
        lambda entry: any(character.isspace() for character in entry),
        "must not contain whitespace.",
    ),
    (lambda entry: "`" in entry, "must not contain a backtick."),
    (
        lambda entry: entry.lower() == "toml",
        'must not be "toml"; TOML fences are always scanned.',
    ),
)


def _validate_language(entry: str, location: str) -> None:
    """Validate one configured fence language.

    Raises
    ------
    ConfigurationError
        If the entry violates the first applicable language rule.
    """
    for is_invalid, suffix in _LANGUAGE_RULES:
        if is_invalid(entry):
            message = f"{location} {suffix}"
            raise ConfigurationError(message)


def validate_mapping_keys(
    mapping: cabc.Mapping[str, object] | None,
    allowed_keys: set[str],
    context: str,
) -> None:
    """Validate that a configuration mapping contains only allowed keys.

    Parameters
    ----------
    mapping : collections.abc.Mapping[str, object] | None
        Configuration values to validate. ``None`` represents an omitted
        optional table and is accepted.
    allowed_keys : set[str]
        Keys accepted by the configuration record.
    context : str
        Configuration path used to identify unknown keys in an error message.

    Raises
    ------
    ConfigurationError
        If ``mapping`` contains keys outside ``allowed_keys``. Unknown keys
        are sorted in the message for deterministic diagnostics.

    Examples
    --------
    >>> validate_mapping_keys({"version": "1.0"}, {"version"}, "release")
    >>> validate_mapping_keys(None, {"version"}, "release")
    """
    if mapping is None:
        return
    unknown = set(mapping) - allowed_keys
    if unknown:
        joined = ", ".join(sorted(unknown))
        suffix = "(s)" if context.endswith(" section") else " option(s)"
        message = f"Unknown {context}{suffix}: {joined}."
        raise ConfigurationError(message)


def validate_segments(
    segments: tuple[str, ...], field_name: str, *, is_indexed: bool = True
) -> None:
    """Validate that path or selector segments have no surrounding spaces.

    Parameters
    ----------
    segments : tuple[str, ...]
        Path or selector segments to validate.
    field_name : str
        Configuration field name used in an error message.
    is_indexed : bool, default=True
        Whether to append the invalid segment's zero-based index to
        ``field_name`` in an error message.

    Raises
    ------
    ConfigurationError
        If a segment is blank or has leading or trailing whitespace.

    Examples
    --------
    >>> validate_segments(("target", "cfg(unix)"), "selectors")
    >>> validate_segments(("target",), "selector", is_indexed=False)
    """
    for index, segment in enumerate(segments):
        if not segment.strip() or segment != segment.strip():
            location = f"{field_name}[{index}]" if is_indexed else field_name
            message = (
                f"{location} must be non-blank and have no leading or "
                "trailing whitespace."
            )
            raise ConfigurationError(message)
