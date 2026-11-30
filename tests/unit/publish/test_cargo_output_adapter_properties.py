"""Property tests for cargo output adapter classification and name parsing."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.cargo_registry_output import extract_published_registry

from .adapter_test_helpers import parse_publish_failure

_MARKER_VERSION = "failed to select a version for the requirement"
_MARKER_PACKAGE = "no matching package named"
_MARKER_INDEX = "location searched: crates.io index"
_VALID_CRATE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")

_crate_names = st.from_regex(r"[A-Za-z_][A-Za-z0-9_-]*", fullmatch=True)
_versions = st.from_regex(r"[0-9]+\.[0-9]+\.[0-9]+", fullmatch=True)
_registries = st.from_regex(r"[A-Za-z0-9_.-]+", fullmatch=True)
_status_forms = st.sampled_from([
    ("Published", "at"),
    ("Uploaded", "to"),
])
_quote_pairs = st.sampled_from([
    ("backtick", "`", "`"),
    ("single", "'", "'"),
    ("double", '"', '"'),
])


@st.composite
def _both_markers_stderr(
    draw: st.DrawFn,
) -> tuple[str, str]:
    """Generate ``(crate_name, stderr)`` with both index-miss markers present."""
    name = draw(_crate_names)
    _label, open_q, close_q = draw(_quote_pairs)
    version = draw(st.from_regex(r"\^[0-9]+(\.[0-9]+){0,2}", fullmatch=True))
    prefix = draw(st.text(max_size=40))
    suffix = draw(st.text(max_size=40))
    stderr = (
        f"{prefix}"
        f'{_MARKER_VERSION} {open_q}{name} = "{version}"{close_q}\n'
        f"{_MARKER_INDEX}\n"
        f"{suffix}"
    )
    return name, stderr


@st.composite
def _absent_package_stderr(
    draw: st.DrawFn,
) -> tuple[str, str]:
    """Generate ``(crate_name, stderr)`` for the absent-package diagnostic."""
    name = draw(_crate_names)
    _label, open_q, close_q = draw(_quote_pairs)
    prefix = draw(st.text(max_size=40))
    suffix = draw(st.text(max_size=40))
    stderr = (
        f"{prefix}"
        f"{_MARKER_PACKAGE} {open_q}{name}{close_q} found\n"
        f"{_MARKER_INDEX}\n"
        f"{suffix}"
    )
    return name, stderr


def _randomly_cased(text: str) -> st.SearchStrategy[str]:
    """Return a strategy selecting each character's case independently."""
    return st.lists(st.booleans(), min_size=len(text), max_size=len(text)).map(
        lambda flags: "".join(
            char.upper() if flag else char.lower()
            for char, flag in zip(text, flags, strict=True)
        )
    )


@given(stdout=st.text(), stderr=st.text())
@settings(max_examples=100)
def test_parse_index_lookup_failure_success_always_returns_none(
    stdout: str, stderr: str
) -> None:
    """A zero exit code always produces None regardless of output content."""
    assert parse_publish_failure(0, stdout, stderr) is None, (
        "a zero exit code must never classify as an index-lookup failure"
    )


@given(case=_both_markers_stderr(), exit_code=st.integers(min_value=1, max_value=255))
@settings(max_examples=80)
def test_parse_index_lookup_failure_both_markers_nonzero_returns_failure(
    case: tuple[str, str], exit_code: int
) -> None:
    """Both index-miss markers with a non-zero exit code produce a failure."""
    _name, stderr = case
    result = parse_publish_failure(exit_code, "", stderr)
    assert result is not None, (
        "both index-miss markers with a non-zero exit code must classify"
    )


@given(
    case=_absent_package_stderr(),
    exit_code=st.integers(min_value=1, max_value=255),
)
@settings(max_examples=80)
def test_parse_index_lookup_failure_absent_package_markers_return_failure(
    case: tuple[str, str], exit_code: int
) -> None:
    """The absent-package diagnostic with a non-zero exit code classifies."""
    name, stderr = case
    result = parse_publish_failure(exit_code, "", stderr)
    assert result is not None, (
        "the absent-package diagnostic with a non-zero exit code must classify"
    )
    assert result.missing_dependency_name == name, (
        "the absent-package diagnostic must yield the parsed dependency name"
    )


@given(
    stdout=st.text().filter(lambda s: _MARKER_INDEX.lower() not in s.lower()),
    stderr=st.text().filter(lambda s: _MARKER_INDEX.lower() not in s.lower()),
    exit_code=st.integers(min_value=1, max_value=255),
)
@settings(max_examples=80)
def test_parse_index_lookup_failure_missing_index_marker_returns_none(
    stdout: str, stderr: str, exit_code: int
) -> None:
    """Absence of the crates.io index marker always produces None."""
    assert parse_publish_failure(exit_code, stdout, stderr) is None, (
        "output lacking the crates.io index marker must not classify"
    )


@given(case=_both_markers_stderr(), exit_code=st.integers(min_value=1, max_value=255))
@settings(max_examples=80)
def test_parse_index_lookup_failure_extracted_name_matches_crate_name_pattern(
    case: tuple[str, str], exit_code: int
) -> None:
    """When a name is extracted it always matches the valid crate-name pattern."""
    _name, stderr = case
    result = parse_publish_failure(exit_code, "", stderr)
    if result is not None and result.missing_dependency_name is not None:
        assert _VALID_CRATE_NAME_RE.match(result.missing_dependency_name), (
            "an extracted dependency name must match the crate-name pattern"
        )


@given(
    version_marker=_randomly_cased(_MARKER_VERSION),
    index_marker=_randomly_cased(_MARKER_INDEX),
    name=_crate_names,
    exit_code=st.integers(min_value=1, max_value=255),
)
@settings(max_examples=80)
def test_parse_index_lookup_failure_matches_markers_case_insensitively(
    version_marker: str, index_marker: str, name: str, exit_code: int
) -> None:
    """Marker matching and name extraction honour the re.IGNORECASE contract.

    The production markers are matched case-insensitively, so cargo output with
    arbitrarily cased markers must still classify as an index-lookup failure and
    yield the parsed dependency name.
    """
    stderr = f'{version_marker} `{name} = "^1.0"`\n{index_marker}'
    result = parse_publish_failure(exit_code, "", stderr)
    assert result is not None, (
        "arbitrarily cased markers must still classify as an index-lookup failure"
    )
    assert result.missing_dependency_name == name, (
        "the dependency name must be extracted despite marker casing"
    )


@given(
    package_marker=_randomly_cased(_MARKER_PACKAGE),
    index_marker=_randomly_cased(_MARKER_INDEX),
    name=_crate_names,
    exit_code=st.integers(min_value=1, max_value=255),
)
@settings(max_examples=80)
def test_parse_index_lookup_failure_absent_package_matches_case_insensitively(
    package_marker: str, index_marker: str, name: str, exit_code: int
) -> None:
    """The absent-package diagnostic also honours the re.IGNORECASE contract."""
    stderr = f"{package_marker} `{name}` found\n{index_marker}"
    result = parse_publish_failure(exit_code, "", stderr)
    assert result is not None, (
        "arbitrarily cased absent-package markers must still classify"
    )
    assert result.missing_dependency_name == name, (
        "the dependency name must be extracted despite marker casing"
    )


@st.composite
def _registry_status_line(
    draw: st.DrawFn,
) -> tuple[str, str, str, str]:
    """Generate a Cargo publish status line and the evidence it carries."""
    status, preposition = draw(_status_forms)
    name = draw(_crate_names)
    version = draw(_versions)
    registry = draw(_registries)
    backticks = draw(st.booleans())
    rendered_registry = f"`{registry}`" if backticks else registry
    line = f"    {status} {name} v{version} {preposition} registry {rendered_registry}"
    return name, version, registry, line


@given(case=_registry_status_line())
@settings(max_examples=80)
def test_extract_published_registry_matches_current_crate(
    case: tuple[str, str, str, str],
) -> None:
    """A generated status line yields its registry for the matching crate."""
    name, version, registry, line = case
    result = CargoSubprocessResult(exit_code=0, stdout="", stderr=line)

    assert (
        extract_published_registry(
            crate_name=name, crate_version=version, result=result
        )
        == registry
    ), "Cargo's status line is authoritative for the current crate and version"


@given(
    case=_registry_status_line(),
    other_name=_crate_names,
    other_version=_versions,
)
@settings(max_examples=80)
def test_extract_published_registry_ignores_mismatched_crate(
    case: tuple[str, str, str, str],
    other_name: str,
    other_version: str,
) -> None:
    """A line for another crate or version is never attributed to this one."""
    name, version, _registry, line = case
    if other_name == name:
        other_name = f"{name}_other"
    if other_version == version:
        other_version = f"{version}-other"
    result = CargoSubprocessResult(exit_code=0, stdout="", stderr=line)

    assert (
        extract_published_registry(
            crate_name=other_name, crate_version=other_version, result=result
        )
        is None
    ), "mismatched crate evidence must not name a registry"


@given(case=_registry_status_line(), registry=_registries)
@settings(max_examples=80)
def test_extract_published_registry_rejects_conflicting_lines(
    case: tuple[str, str, str, str], registry: str
) -> None:
    """Conflicting registry reports for one crate produce no answer."""
    name, version, original_registry, line = case
    if registry == original_registry:
        registry = f"{registry}-other"
    stderr = f"{line}\n    Uploaded {name} v{version} to registry `{registry}`"
    result = CargoSubprocessResult(exit_code=0, stdout="", stderr=stderr)

    assert (
        extract_published_registry(
            crate_name=name, crate_version=version, result=result
        )
        is None
    ), "conflicting registries must be reported as unknown, not guessed"
