"""Unit tests for the previous-version advisory left after a bump.

The documentation pass rewrites version strings inside TOML fences and
configured Cargo commands only. Everything else survives the pass by design, so
the operator needs a list of what still names the previous version. These tests
pin the match boundaries, the exemption rules, and the ordering.
"""

import pytest

from lading.commands import bump_docs_markers, bump_docs_references

_PREVIOUS = "0.1.0-beta4"


def _report(text: str, *versions: str) -> list[tuple[int, str]]:
    """Return the advisory hits for ``text`` as ``(line, version)`` pairs."""
    references = bump_docs_references.remaining_references(
        text, versions or (_PREVIOUS,)
    )
    return [(reference.line, reference.version) for reference in references]


@pytest.mark.parametrize(
    ("line", "reported", "versions"),
    [
        pytest.param(
            f"This guide documents Netsuke v{_PREVIOUS}",
            True,
            (_PREVIOUS,),
            id="prose-v",
        ),
        pytest.param(
            f"This guide documents Netsuke {_PREVIOUS}",
            True,
            (_PREVIOUS,),
            id="prose-bare",
        ),
        pytest.param(
            f"See https://example.test/releases/tag/v{_PREVIOUS}",
            True,
            (_PREVIOUS,),
            id="url",
        ),
        pytest.param(f"expected-version: {_PREVIOUS}", True, (_PREVIOUS,), id="yaml"),
        pytest.param(f'"version": "{_PREVIOUS}"', True, (_PREVIOUS,), id="json"),
        pytest.param(
            f"The v{_PREVIOUS} MSI installed to C:",
            True,
            (_PREVIOUS,),
            id="history",
        ),
        pytest.param(
            f"We shipped {_PREVIOUS}.",
            True,
            (_PREVIOUS,),
            id="sentence-final-period",
        ),
        pytest.param(
            "Nothing here mentions a version.",
            False,
            (_PREVIOUS,),
            id="no-version",
        ),
        pytest.param(
            "The 0.1.0-beta45 build is unrelated.",
            False,
            (_PREVIOUS,),
            id="longer-token",
        ),
        pytest.param(
            "The 10.1.0-beta4 build is unrelated.",
            False,
            (_PREVIOUS,),
            id="longer-prefix",
        ),
        pytest.param(
            f"We moved from {_PREVIOUS}-rc1 later.",
            False,
            (_PREVIOUS,),
            id="prefixed-suffix",
        ),
        pytest.param(
            f"We moved to {_PREVIOUS}+local.",
            False,
            (_PREVIOUS,),
            id="build-metadata",
        ),
        pytest.param(
            "A version-shaped word 1.2.3.4 stays put.",
            False,
            ("1.2.3",),
            id="four-parts",
        ),
    ],
)
def test_match_boundaries(
    line: str, *, reported: bool, versions: tuple[str, ...]
) -> None:
    """A version token matches whole, never as part of a longer token."""
    hits = _report(f"{line}\n", *versions)

    assert bool(hits) is reported, (
        f"{line!r} must be {'reported' if reported else 'ignored'}; got {hits!r}"
    )


def test_an_upper_case_prefix_is_reported_as_the_bare_version() -> None:
    """The ``v`` prefix may be upper case; the report names the bare version."""
    assert _report(f"Tagged V{_PREVIOUS}\n") == [(1, _PREVIOUS)], (
        "an upper-case prefix must still name the bare previous version"
    )


def test_each_matching_line_is_reported_once_in_order() -> None:
    """Repeated hits keep document order and each line is reported once."""
    text = f"first v{_PREVIOUS}\nunrelated\nsecond {_PREVIOUS} and again {_PREVIOUS}\n"

    assert _report(text) == [(1, _PREVIOUS), (3, _PREVIOUS)], (
        "one hit per matching line, in document order"
    )


def test_multiple_previous_versions_are_grouped_in_sorted_order() -> None:
    """Several previous versions are reported in a stable version order."""
    text = "old 0.0.9 here\nold 0.1.0-beta4 here\n"

    assert _report(text, "0.1.0-beta4", "0.0.9") == [
        (1, "0.0.9"),
        (2, "0.1.0-beta4"),
    ], "the report must be sorted by line, independent of version order"


def test_the_target_version_is_never_reported() -> None:
    """A line naming the target version is not a survivor."""
    assert _report("Now at 0.1.0\n") == [], (
        "the target version must not appear as a previous reference"
    )


def test_a_marker_on_the_line_exempts_that_line() -> None:
    """A same-line marker acknowledges one historical mention."""
    text = (
        f"<!-- lading: no-bump --> The v{_PREVIOUS} MSI installed here.\n"
        f"Still at v{_PREVIOUS}.\n"
    )

    assert _report(text) == [(2, _PREVIOUS)], "only the unmarked line may be reported"


def test_a_marker_only_line_exempts_the_line_below_it() -> None:
    """The fence convention's own-line marker acknowledges the next line."""
    text = (
        "<!-- lading: no-bump -->\n"
        f"The v{_PREVIOUS} MSI installed here.\n"
        "\n"
        f"Still at v{_PREVIOUS}.\n"
    )

    assert _report(text) == [(4, _PREVIOUS)], (
        "only the line below the blank line may be reported"
    )


def test_a_marker_only_line_exempts_only_one_following_line() -> None:
    """The own-line form acknowledges one line, not a whole paragraph."""
    text = f"<!-- lading: no-bump -->\nFirst v{_PREVIOUS}.\nSecond v{_PREVIOUS}.\n"

    assert _report(text) == [(3, _PREVIOUS)], "the second line must still be reported"


def test_a_marker_before_a_fence_exempts_the_whole_fence() -> None:
    """A protected fence's body lines never appear in the advisory."""
    text = (
        "<!-- lading: no-bump -->\n"
        "```yaml\n"
        f"expected-version: {_PREVIOUS}\n"
        "```\n"
        "\n"
        "```yaml\n"
        f"expected-version: {_PREVIOUS}\n"
        "```\n"
    )

    assert _report(text) == [(7, _PREVIOUS)], (
        "only the unprotected fence's body line may be reported"
    )


def test_the_marker_inside_a_fence_body_exempts_only_its_line() -> None:
    """A marker written in fence content acknowledges the line that carries it."""
    text = (
        "```yaml\n"
        f"# <!-- lading: no-bump --> pinned {_PREVIOUS}\n"
        f"expected-version: {_PREVIOUS}\n"
        "```\n"
    )

    assert _report(text) == [(3, _PREVIOUS)], (
        "a marker in the body must exempt its own line, not the fence"
    )


def test_markdown_containers_keep_line_numbers_aligned() -> None:
    """Block quotes and list items do not shift the reported line numbers."""
    text = (
        "# Title\n"
        "\n"
        f"> quoted v{_PREVIOUS}\n"
        "\n"
        f"- listed v{_PREVIOUS}\n"
        f"- second {_PREVIOUS}\n"
    )

    assert _report(text) == [(3, _PREVIOUS), (5, _PREVIOUS), (6, _PREVIOUS)], (
        "container prefixes must not shift line numbers"
    )


def test_no_previous_versions_yields_no_hits() -> None:
    """Without a previous version there is nothing to look for."""
    assert _report(f"mentions v{_PREVIOUS}\n", "") == [], (
        "an empty version set must not degrade into a match-all scan"
    )


def test_empty_previous_version_is_ignored() -> None:
    """An empty string would match everywhere, so it is skipped."""
    assert not bump_docs_references.remaining_references("text\n", ("",)), (
        "an empty version must not be treated as a matcher"
    )


def test_exempt_line_numbers_reports_zero_based_indices() -> None:
    """The marker query exposes 0-based indices for the scanner."""
    text = "<!-- lading: no-bump -->\n```yaml\nkept: yes\n```\n```yaml\nkept: no\n```\n"

    assert bump_docs_markers.exempt_line_numbers(text) == frozenset({0, 1, 2, 3}), (
        "the marked comment line and the whole protected fence must be exempt"
    )
