"""Property tests for the previous-version advisory.

The named examples pin the boundaries a maintainer cares about. These
properties pin the invariants that must hold for any line-shaped input: a hit
always names a line that really carries the version, the order is stable, and
the scan is a pure function of its inputs.
"""

import hypothesis.strategies as st
from hypothesis import given

from lading.commands import bump_docs_references

_PREVIOUS = "0.1.0-beta4"
_LINE_CHARACTERS = st.sampled_from(" abcxyz019.-_+vV/:[]\"'`{}!?,;:()#*|=")
_LINE = st.text(alphabet=_LINE_CHARACTERS, max_size=60)


_DOCUMENT = st.lists(_LINE, max_size=6).map(lambda items: "\n".join([*items, ""]))


@st.composite
def _document_with_a_reference(draw: st.DrawFn) -> tuple[str, int]:
    """Return a document and the 1-based line that embeds the version.

    The version is embedded so the property is not vacuous on documents that
    happen to contain no match at all.

    Returns
    -------
    tuple[str, int]
        The document text and the 1-based line that embeds the version.
    """
    before = draw(st.lists(_LINE, max_size=3))
    prefix = draw(st.sampled_from(["v", "V", ""]))
    wrapper = draw(st.sampled_from(["{}", "({})", "`{}`", "{}."]))
    line = f"note {wrapper.format(f'{prefix}{_PREVIOUS}')}"
    after = draw(st.lists(_LINE, max_size=3))
    lines = [*before, line, *after]
    return "\n".join([*lines, ""]), len(before) + 1


def _line_text(document: str, line: int) -> str:
    """Return the 1-based line ``line`` of ``document``."""
    return document.split("\n")[line - 1]


@given(document=_document_with_a_reference())
def test_every_hit_names_a_line_that_carries_the_version(
    document: tuple[str, int],
) -> None:
    """A reported line really contains the previous version."""
    text, embedded_line = document

    references = bump_docs_references.remaining_references(text, (_PREVIOUS,))

    assert references, "the embedded reference must be reported"
    for reference in references:
        assert reference.version == _PREVIOUS, "the hit must name the previous version"
        assert _PREVIOUS in _line_text(text, reference.line), (
            f"line {reference.line} must contain {_PREVIOUS!r}; "
            f"got {_line_text(text, reference.line)!r}"
        )
    assert any(reference.line == embedded_line for reference in references), (
        "the line that embeds the version must be among the hits"
    )


@given(document=_document_with_a_reference())
def test_hits_are_unique_and_sorted_by_line(document: tuple[str, int]) -> None:
    """The report is deterministic and never repeats a ``(line, version)``."""
    text, _embedded_line = document

    references = bump_docs_references.remaining_references(text, (_PREVIOUS,))
    lines = [reference.line for reference in references]

    assert lines == sorted(lines), "hits must be sorted by line"
    assert len(lines) == len(set(lines)), "a line must be reported once per version"


@given(document=_document_with_a_reference())
def test_hits_are_independent_of_version_order(document: tuple[str, int]) -> None:
    """Permuting the requested versions does not reorder the report."""
    text, _embedded_line = document
    first = bump_docs_references.remaining_references(text, ("0.1.0-beta4", "0.0.9"))
    second = bump_docs_references.remaining_references(text, ("0.0.9", "0.1.0-beta4"))

    assert first == second, "the report must not depend on the version order"


def test_a_trailing_extension_is_never_a_match() -> None:
    """A version extended by a suffix names a different release."""
    text = "\n".join(
        f"pinned {prefix}{_PREVIOUS}{suffix}"
        for prefix in ("", "v")
        for suffix in ("-rc1", "+local", "0")
    )

    assert not bump_docs_references.remaining_references(text, (_PREVIOUS,)), (
        "an extended version must not be reported as the previous version"
    )


@given(document=_document_with_a_reference())
def test_an_acknowledging_marker_silences_every_hit(
    document: tuple[str, int],
) -> None:
    """Acknowledging every line yields an empty report."""
    text, _embedded_line = document
    acknowledged = "".join(
        f"<!-- lading: no-bump --> {line}\n" for line in text.split("\n") if line
    )

    assert bump_docs_references.remaining_references(text, (_PREVIOUS,)), (
        "the unacknowledged control must report a hit, or the result is vacuous"
    )
    assert not bump_docs_references.remaining_references(acknowledged, (_PREVIOUS,)), (
        "every acknowledged line must be exempt"
    )
