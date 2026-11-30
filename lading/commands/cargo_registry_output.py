"""Extract display-only registry evidence from Cargo publish output.

Cargo's own success status line is the only authoritative evidence of the
registry a live publish targeted: lading never passes ``--registry``, and a
crate's manifest may or may not restrict publication. This module owns that
parsing boundary so :mod:`lading.commands.publish_pipeline` can report the
observed registry without knowing Cargo's status-line forms.

The answer is display data only. It never changes Cargo argv, publication
behaviour, or the command outcome.
"""

import logging
import re
import typing as typ

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.commands.cargo_output_adapter import CargoSubprocessResult

LOGGER = logging.getLogger(__name__)

# Cargo reports a successful live publication in one of two status forms. The
# registry is usually backtick-quoted, so the pattern accepts the backticks as
# optional punctuation rather than as part of the name.
_PUBLISHED_REGISTRY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^\s*Published\s+(?P<name>[A-Za-z0-9_.-]+)\s+v(?P<version>\S+)\s+"
        r"at\s+registry\s+`?(?P<registry>[^`\s]+)`?\s*$",
        re.MULTILINE,
    ),
    re.compile(
        r"^\s*Uploaded\s+(?P<name>[A-Za-z0-9_.-]+)\s+v(?P<version>\S+)\s+"
        r"to\s+registry\s+`?(?P<registry>[^`\s]+)`?\s*$",
        re.MULTILINE,
    ),
)

# Cargo can be forced to colour its status lines even when stderr is a pipe.
# The escapes carry no registry evidence, so strip them before matching rather
# than teaching every pattern about SGR sequences.
_ANSI_ESCAPE_SEQUENCE = re.compile(r"\x1b\[[0-9;]*[ -/]*[@-~]")


def _strip_ansi(text: str) -> str:
    """Return ``text`` without ANSI escape sequences."""
    return _ANSI_ESCAPE_SEQUENCE.sub("", text)


def extract_published_registry(
    *,
    crate_name: str,
    crate_version: str,
    result: CargoSubprocessResult,
) -> str | None:
    """Return the registry Cargo reported for a successful live publish.

    Cargo's status line is the only authoritative evidence of the target
    registry: lading never passes ``--registry`` and a crate's manifest may or
    may not restrict publication. The line is matched against the current crate
    and version so a stale or adjacent line cannot be attributed to this
    invocation.

    Parameters
    ----------
    crate_name : str
        Name of the crate whose publish invocation produced ``result``.
    crate_version : str
        Version of that crate, without a leading ``v``.
    result : CargoSubprocessResult
        Completed Cargo invocation output.

    Returns
    -------
    str | None
        The registry name when Cargo reported exactly one registry for this
        crate and version; otherwise :data:`None` when the line is missing,
        names another crate or version, or reports conflicting registries.

    Examples
    --------
    >>> from lading.commands.cargo_output_adapter import CargoSubprocessResult
    >>> result = CargoSubprocessResult(
    ...     0,
    ...     "",
    ...     "    Published alpha v0.1.0 at registry `crates-io`",
    ... )
    >>> extract_published_registry(
    ...     crate_name="alpha", crate_version="0.1.0", result=result
    ... )
    'crates-io'

    A different crate version is not this invocation's evidence:

    >>> extract_published_registry(
    ...     crate_name="alpha", crate_version="0.2.0", result=result
    ... ) is None
    True
    """
    registries = [
        match.group("registry")
        for stream in (_strip_ansi(result.stderr), _strip_ansi(result.stdout))
        for pattern in _PUBLISHED_REGISTRY_PATTERNS
        for match in pattern.finditer(stream)
        if match.group("name") == crate_name and match.group("version") == crate_version
    ]
    if not registries:
        return None
    unique_registries = set(registries)
    if len(unique_registries) != 1:
        LOGGER.debug(
            "cargo publish status for %s@%s named conflicting registries: %s",
            crate_name,
            crate_version,
            ", ".join(sorted(unique_registries)),
        )
        return None
    return unique_registries.pop()


__all__ = ["extract_published_registry"]
