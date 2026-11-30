"""Adapt cargo subprocess output into structured command failures.

Cargo emits registry and resolver failures as process output. Higher-level
publish logic should not need to know the exact stderr/stdout markers that
identify one diagnostic shape, so this module owns that parsing boundary and
returns typed value objects instead.

Callers pass the crate name, cargo subcommand, and raw subprocess result to
``parse_index_lookup_failure``. When the output matches either of Cargo's
crates.io index-lookup diagnostics, the function returns
``CargoIndexLookupFailure`` with the original process streams and the extracted
missing dependency name. Cargo reports a dependency that exists at a
non-matching version differently from one that is absent from the index
entirely; both shapes are recognized. The adapter likewise recognizes Cargo's
already-published registry diagnostic as ``CargoAlreadyPublishedFailure``.
Non-matching or successful invocations return ``None``.

``extract_published_registry`` is a display-only query. After a live publish
succeeds it reads Cargo's own ``Published <name> v<version> at registry
<registry>`` or ``Uploaded <name> v<version> to registry <registry>`` status
line, matching the current crate and version. It returns :data:`None` when the
line is absent, ambiguous, or names a different crate or version; publication
behaviour never depends on it.

Example
-------
```python
from lading.commands.cargo_output_adapter import parse_index_lookup_failure

failure = parse_index_lookup_failure(
    crate_name="beta",
    subcommand="package",
    result=CargoSubprocessResult(
        exit_code=101,
        stdout="",
        stderr=cargo_stderr,
    ),
)
if failure is not None:
    handle_index_lookup_failure(failure)
```
"""

import dataclasses as dc
import logging
import re
import typing as typ

LOGGER = logging.getLogger(__name__)

_INDEX_MISSING_VERSION_MARKERS: tuple[str, ...] = (
    "failed to select a version for the requirement",
    "location searched: crates.io index",
)

# Cargo uses a different diagnostic when the dependency is absent from the
# index entirely rather than present at a non-matching version. This is the
# first-publication case for a newly extracted crate, so the dry-run override
# must recognize it too.
_INDEX_MISSING_PACKAGE_MARKERS: tuple[str, ...] = (
    "no matching package named",
    "location searched: crates.io index",
)

_INDEX_MISS_MARKER_SETS: tuple[tuple[str, ...], ...] = (
    _INDEX_MISSING_VERSION_MARKERS,
    _INDEX_MISSING_PACKAGE_MARKERS,
)

_ALREADY_PUBLISHED_MARKERS: tuple[str, ...] = (
    "already uploaded",
    "already published",
    "already exists on crates.io",
    "already exists on crates.io index",
)
_CARGO_REGISTRY_ERROR_CODE = 101

# Capture the dependency crate name from cargo's index-lookup error, e.g.
#   failed to select a version for the requirement `inner_crate = "^0.8.0"`
_INDEX_MISSING_VERSION_NAME_PATTERN = re.compile(
    "failed to select a version for the requirement [`'\"]"  # ruff: ignore[unraw-re-pattern] - keeps escaped quote pattern for cargo diagnostics
    r"(?P<name>[A-Za-z_][A-Za-z0-9_-]*)\s*=",
    re.IGNORECASE,
)

# Capture the dependency crate name from cargo's absent-package error, e.g.
#   no matching package named `inner_crate` found
_INDEX_MISSING_PACKAGE_NAME_PATTERN = re.compile(
    r"no matching package named [`'\"]"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_-]*)[`'\"]?\s+found",
    re.IGNORECASE,
)

_INDEX_MISS_NAME_PATTERNS: tuple[re.Pattern[str], ...] = (
    _INDEX_MISSING_VERSION_NAME_PATTERN,
    _INDEX_MISSING_PACKAGE_NAME_PATTERN,
)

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


@dc.dataclass(frozen=True, slots=True)
class CargoSubprocessResult:
    """Raw process output from a single cargo invocation.

    Attributes
    ----------
    exit_code : int
        Process exit code returned by the cargo subprocess.
    stdout : str
        Standard output stream captured from the cargo subprocess.
    stderr : str
        Standard error stream captured from the cargo subprocess.
    """

    exit_code: int
    stdout: str
    stderr: str


@dc.dataclass(frozen=True, slots=True)
class CargoIndexLookupFailure:
    """Represents a cargo failure where the index could not resolve a dependency.

    Attributes
    ----------
    crate_name : str
        Name of the crate whose cargo invocation failed.
    subcommand : Literal["package", "publish"]
        Cargo subcommand that produced the failure.
    exit_code : int
        Non-zero process exit code from the failed cargo subprocess.
    stdout : str
        Standard output stream captured from the failed subprocess.
    stderr : str
        Standard error stream captured from the failed subprocess.
    missing_dependency_name : str | None
        Name of the dependency crate that could not be resolved from the
        crates.io index, or :data:`None` if name extraction failed.
    """

    crate_name: str
    subcommand: typ.Literal["package", "publish"]
    exit_code: int
    stdout: str
    stderr: str
    missing_dependency_name: str | None


@dc.dataclass(frozen=True, slots=True)
class CargoAlreadyPublishedFailure:
    """Represents Cargo reporting an already-published crate version.

    Attributes
    ----------
    exit_code : int
        Non-zero process exit code from Cargo's registry failure.
    stdout : str
        Standard output stream captured from the failed subprocess.
    stderr : str
        Standard error stream captured from the failed subprocess.
    """

    exit_code: int
    stdout: str
    stderr: str


def parse_index_lookup_failure(
    *,
    crate_name: str,
    subcommand: typ.Literal["package", "publish"],
    result: CargoSubprocessResult,
) -> CargoIndexLookupFailure | None:
    r"""Return a structured index-lookup failure parsed from cargo output.

    Parameters
    ----------
    crate_name:
        Name of the crate whose cargo invocation produced ``stdout`` and
        ``stderr``.
    subcommand:
        Cargo subcommand that produced the output. Currently limited to the
        publish workflow's ``package`` and ``publish`` phases.
    result:
        Raw process output from the cargo invocation.

    Returns
    -------
    CargoIndexLookupFailure | None
        A structured failure when cargo could not resolve a dependency from
        the crates.io index, otherwise :data:`None`.

    Examples
    --------
    A dependency present at a non-matching version:

    >>> stderr = (
    ...     "failed to select a version for the requirement "
    ...     '`inner_crate = "^0.8.0"`\n'
    ...     "location searched: crates.io index"
    ... )
    >>> parse_index_lookup_failure(
    ...     crate_name="beta",
    ...     subcommand="package",
    ...     result=CargoSubprocessResult(101, "", stderr),
    ... ).missing_dependency_name
    'inner_crate'

    A dependency absent from the index entirely:

    >>> stderr = (
    ...     "no matching package named `inner_crate` found\n"
    ...     "location searched: crates.io index"
    ... )
    >>> parse_index_lookup_failure(
    ...     crate_name="beta",
    ...     subcommand="package",
    ...     result=CargoSubprocessResult(101, "", stderr),
    ... ).missing_dependency_name
    'inner_crate'
    """
    if result.exit_code == 0:
        return None

    haystack = f"{result.stdout}\n{result.stderr}"
    if not _output_matches_index_markers(haystack):
        LOGGER.debug(
            "cargo %s for crate %s exited %d without index-lookup markers; "
            "not classifying as an index-miss failure",
            subcommand,
            crate_name,
            result.exit_code,
        )
        return None

    return _build_index_lookup_failure(
        crate_name=crate_name,
        subcommand=subcommand,
        result=result,
    )


def parse_already_published_failure(
    result: CargoSubprocessResult,
) -> CargoAlreadyPublishedFailure | None:
    """Classify a Cargo registry failure for an existing crate version.

    Parameters
    ----------
    result : CargoSubprocessResult
        Completed Cargo invocation to classify.

    Returns
    -------
    CargoAlreadyPublishedFailure | None
        A typed failure preserving the process output streams when Cargo exits
        with the registry error code and either output stream contains an
        already-published diagnostic marker; otherwise, :data:`None`.

    Examples
    --------
    >>> result = CargoSubprocessResult(
    ...     exit_code=101,
    ...     stdout="registry output",
    ...     stderr="error: crate already published",
    ... )
    >>> failure = parse_already_published_failure(result)
    >>> failure.stdout, failure.stderr
    ('registry output', 'error: crate already published')
    """
    if result.exit_code != _CARGO_REGISTRY_ERROR_CODE:
        return None

    haystack = f"{result.stdout}\n{result.stderr}".lower()
    if not any(marker in haystack for marker in _ALREADY_PUBLISHED_MARKERS):
        return None

    return CargoAlreadyPublishedFailure(
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
    )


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
        for stream in (result.stderr, result.stdout)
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


def _output_matches_index_markers(haystack: str) -> bool:
    """Return whether any crates.io index-miss diagnostic shape appears."""
    return any(
        all(
            re.search(re.escape(marker), haystack, re.IGNORECASE)
            for marker in marker_set
        )
        for marker_set in _INDEX_MISS_MARKER_SETS
    )


def _build_index_lookup_failure(
    *,
    crate_name: str,
    subcommand: typ.Literal["package", "publish"],
    result: CargoSubprocessResult,
) -> CargoIndexLookupFailure:
    """Assemble the structured failure once cargo output matched the markers."""
    missing_dependency_name = _extract_missing_dependency_name(
        result.stdout, result.stderr
    )
    LOGGER.debug(
        "cargo %s for crate %s classified as an index-lookup failure "
        "(missing dependency: %s)",
        subcommand,
        crate_name,
        missing_dependency_name
        if missing_dependency_name is not None
        else "<unparsed>",
    )
    return CargoIndexLookupFailure(
        crate_name=crate_name,
        subcommand=subcommand,
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
        missing_dependency_name=missing_dependency_name,
    )


def _extract_missing_dependency_name(stdout: str, stderr: str) -> str | None:
    """Return the missing dependency crate name parsed from cargo output."""
    # Cargo writes primary diagnostics to stderr. If both streams happen to
    # match a name pattern, prefer the stderr name as the most relevant failure
    # detail and leave conflicting stdout as secondary.
    for stream in (stderr, stdout):
        for pattern in _INDEX_MISS_NAME_PATTERNS:
            match = pattern.search(stream)
            if match is not None:
                return match.group("name")
    return None
