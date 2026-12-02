"""Unit and property tests for the ``no-bump`` fence marker.

A TOML fence is protected when the marker appears in the contiguous run of
``html_block`` tokens directly before it at the same nesting level. A protected
fence is copied from the original source, so its marker, indentation, closing
marker, and final newline survive byte-for-byte.
"""

import hypothesis.strategies as st
import pytest
from hypothesis import given

from lading.commands import bump_commands, bump_docs_fences, bump_docs_markdown
from lading.commands.bump_docs_markdown import NO_BUMP_MARKER as MARKER


def _toml_fence(version: str, *, opener: str = "```toml", closer: str = "```") -> str:
    """Return a complete TOML dependency fence pinned to ``version``."""
    return f'{opener}\n[dependencies]\nalpha = "{version}"\n{closer}\n'


def _rewrite(text: str) -> tuple[str, bool]:
    """Rewrite ``alpha`` to version ``2.0.0`` in ``text``."""
    return bump_docs_fences.rewrite_markdown_toml_fences(text, {"alpha"}, "2.0.0")


def test_a_protected_fence_before_an_unprotected_fence_is_preserved() -> None:
    """A marker-protected first fence survives while the second is rewritten."""
    protected = f"{MARKER}\n{_toml_fence('0.1.0')}"
    unprotected = _toml_fence("0.1.0")
    text = f"{protected}\n{unprotected}"

    updated, changed = _rewrite(text)

    assert changed is True, "the unprotected fence must be rewritten"
    assert updated == f"{protected}\n{_toml_fence('2.0.0')}", (
        "the first fence must keep its marker and original version"
    )


def test_an_unprotected_fence_before_a_protected_fence_is_rewritten() -> None:
    """Marker state from a later fence must not leak onto an earlier fence."""
    unprotected = _toml_fence("0.1.0")
    protected = f"{MARKER}\n{_toml_fence('0.1.0')}"
    text = f"{unprotected}\n{protected}"

    updated, changed = _rewrite(text)

    assert changed is True, "the unprotected fence must be rewritten"
    assert updated == f"{_toml_fence('2.0.0')}\n{protected}", (
        "the later marker must not protect the earlier fence"
    )


@pytest.mark.parametrize(
    "comments",
    [
        f"<!-- tested-example: before -->\n{MARKER}\n",
        f"{MARKER}\n<!-- tested-example: before -->\n",
    ],
    ids=["marker-last", "marker-first"],
)
def test_the_marker_stacks_with_a_tested_example_comment(comments: str) -> None:
    """A marker and a tested-example comment protect the fence in either order."""
    protected = f"{comments}{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(protected)

    assert changed is False, "a protected-only document reports no change"
    assert updated == protected, "the stacked comments and fence must be identical"


def test_a_blank_line_between_the_marker_and_the_fence_is_allowed() -> None:
    """MarkdownIt emits no token for a blank line, so the run continues."""
    protected = f"{MARKER}\n\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(protected)

    assert changed is False, "the marker must associate across the blank line"
    assert updated == protected, "the protected source must be byte-identical"


@pytest.mark.parametrize(
    "breaker",
    [
        "Some prose\n",
        "# A heading\n",
        "- a list item\n",
    ],
    ids=["prose", "heading", "list"],
)
def test_a_content_block_breaks_the_association(breaker: str) -> None:
    """Prose, a heading, or a list ends the comment run before the fence."""
    text = f"{MARKER}\n{breaker}{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(text)

    assert changed is True, "a non-comment block must break the association"
    assert updated == f"{MARKER}\n{breaker}{_toml_fence('2.0.0')}", (
        "the fence must be rewritten when the marker is separated by content"
    )


def test_a_non_toml_fence_breaks_the_association() -> None:
    """A different fence between the marker and the TOML fence ends the run."""
    text = f"{MARKER}\n```rust\nfn main() {{}}\n```\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(text)

    assert changed is True, "the TOML fence is not adjacent to the marker run"
    assert updated == (
        f"{MARKER}\n```rust\nfn main() {{}}\n```\n{_toml_fence('2.0.0')}"
    ), "only the TOML fence may change"


def test_a_container_boundary_breaks_the_association() -> None:
    """A top-level marker does not protect a fence inside a list item."""
    text = f'{MARKER}\n- ```toml\n  [dependencies]\n  alpha = "0.1.0"\n  ```\n'

    updated, changed = _rewrite(text)

    assert changed is True, "the list item starts a new token level"
    assert 'alpha = "2.0.0"' in updated, "the contained fence must be rewritten"


def test_a_non_comment_html_block_breaks_the_association() -> None:
    """Another HTML block between the marker and fence ends the comment run."""
    text = f"{MARKER}\n<div>Separator</div>\n\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(text)

    assert changed is True, "a non-comment HTML block must break the run"
    assert updated == (f"{MARKER}\n<div>Separator</div>\n\n{_toml_fence('2.0.0')}"), (
        "the marker must not reach across other HTML content"
    )


def test_html_between_two_comments_breaks_the_association() -> None:
    """HTML between two comments makes the block non-comment content."""
    text = f"{MARKER}<span>note</span><!-- note -->\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(text)

    assert changed is True, "the intervening span is not whitespace"
    assert updated == (
        f"{MARKER}<span>note</span><!-- note -->\n{_toml_fence('2.0.0')}"
    ), "the marker must not protect through intervening HTML"


def test_several_comments_on_one_line_still_protect() -> None:
    """Whitespace-separated complete comments form one protectable block."""
    protected = f"<!-- tested-example: before --> {MARKER}\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(protected)

    assert changed is False, "both comments form one comment-only block"
    assert updated == protected, "the protected source must be byte-identical"


def test_a_multi_line_comment_marker_is_recognised() -> None:
    """A comment whose marker spans several lines still protects the fence."""
    marker = "<!--\nlading: no-bump\n-->"
    protected = f"{marker}\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(protected)

    assert changed is False, "the multi-line comment is one html_block token"
    assert updated == protected, "the protected source must be byte-identical"


def test_marker_text_inside_a_fence_body_does_not_protect_it() -> None:
    """A TOML comment that resembles the marker is fence content."""
    text = f'```toml\n# {MARKER}\n[dependencies]\nalpha = "0.1.0"\n```\n'

    updated, changed = _rewrite(text)

    assert changed is True, "fence content is not an html_block token"
    assert updated == text.replace('"0.1.0"', '"2.0.0"'), (
        "the marker comment inside the body must not protect the fence"
    )


@pytest.mark.parametrize(
    "marker",
    [
        "<!--lading:no-bump-->",
        "<!--   lading:   no-bump   -->",
    ],
    ids=["compact", "spaced"],
)
def test_whitespace_inside_the_marker_is_tolerated(marker: str) -> None:
    """The marker pattern tolerates whitespace but keeps its spelling."""
    protected = f"{marker}\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(protected)

    assert changed is False, "a whitespace variant must still protect the fence"
    assert updated == protected, "the marker spelling must be preserved"


@pytest.mark.parametrize(
    "marker",
    ["<!-- LADING: no-bump -->", "<!-- lading: NO-BUMP -->"],
    ids=["upper-case-name", "upper-case-action"],
)
def test_the_marker_is_case_sensitive(marker: str) -> None:
    """A differently cased comment is not the marker."""
    text = f"{marker}\n{_toml_fence('0.1.0')}"

    updated, changed = _rewrite(text)

    assert changed is True, "the marker must match case-sensitively"
    assert updated == f"{marker}\n{_toml_fence('2.0.0')}", (
        "the differently cased comment must not protect the fence"
    )


def test_a_protected_tilde_fence_with_a_longer_closer_is_byte_identical() -> None:
    """The longer closing marker and the missing final newline survive."""
    protected = f'{MARKER}\n~~~toml\n[dependencies]\nalpha = "0.1.0"\n~~~~'

    updated, changed = _rewrite(protected)

    assert changed is False, "the protected fence must not be reconstructed"
    assert updated == protected, "the closer and final newline must be identical"


def test_a_protected_fence_inside_a_block_quote_is_preserved() -> None:
    """A marker and fence at the same block-quote level are associated."""
    protected = f'> {MARKER}\n> ```toml\n> [dependencies]\n> alpha = "0.1.0"\n> ```\n'

    updated, changed = _rewrite(protected)

    assert changed is False, "the quoted fence must be protected"
    assert updated == protected, "the block-quote prefixes must be identical"


def test_a_protected_fence_inside_a_list_item_is_preserved() -> None:
    """A marker and fence in the same list item share a nesting level."""
    protected = f'- {MARKER}\n  ```toml\n  [dependencies]\n  alpha = "0.1.0"\n  ```\n'

    updated, changed = _rewrite(protected)

    assert changed is False, "the list-contained fence must be protected"
    assert updated == protected, "the list indentation must be identical"


def test_a_document_with_only_protected_fences_reports_no_change() -> None:
    """Protected fences never reach the snippet callback."""
    first = f"{MARKER}\n{_toml_fence('0.1.0')}"
    second = f"{MARKER}\n{_toml_fence('0.2.0', opener='~~~toml', closer='~~~')}"
    text = f"{first}\n{second}"

    updated, changed = _rewrite(text)

    assert changed is False, "no protected fence may report a change"
    assert updated == text, "the complete document must be byte-identical"


def test_the_scanner_protects_only_when_it_is_asked() -> None:
    """The shared scanner exposes the marker protection as an opt-in."""
    marked = f"{MARKER}\n{_toml_fence('0.1.0')}"

    def transform(content: str) -> str:
        """Rewrite the dependency version."""
        return content.replace("0.1.0", "2.0.0")

    unprotected = bump_docs_markdown.replace_markdown_fences(marked, "toml", transform)
    protected = bump_docs_markdown.replace_markdown_fences(
        marked,
        "toml",
        transform,
        options=bump_docs_markdown.FenceOptions(protect_no_bump=True),
    )

    assert unprotected == f"{MARKER}\n{_toml_fence('2.0.0')}", (
        "the default must leave the marker inert"
    )
    assert protected == marked, "the TOML pass must opt into protection"


def test_the_marker_does_not_protect_command_fences() -> None:
    """A marked console fence is still rewritten by the command pass."""
    text = f"{MARKER}\n```console\ncargo add alpha@0.1.0\n```\n"

    updated, changed = bump_commands.rewrite_markdown_command_fences(
        text, {"alpha"}, "2.0.0", ("console",)
    )

    assert changed is True, "the command pass must not honour the TOML marker"
    assert "cargo add alpha@2.0.0" in updated, (
        f"the command version must be rewritten: {updated!r}"
    )
    assert MARKER in updated, "the marker itself must remain"


def test_the_transform_is_not_called_for_a_protected_fence() -> None:
    """A protected fence never reaches the snippet callback."""
    seen: list[str] = []

    def transform(content: str) -> str:
        """Record the fence content and rewrite its dependency version."""
        seen.append(content)
        return content.replace("0.1.0", "2.0.0")

    protected = f"{MARKER}\n{_toml_fence('0.1.0')}"
    unprotected = _toml_fence("0.1.0")

    updated = bump_docs_markdown.replace_markdown_fences(
        f"{protected}\n{unprotected}",
        "toml",
        transform,
        options=bump_docs_markdown.FenceOptions(protect_no_bump=True),
    )

    assert seen == ['[dependencies]\nalpha = "0.1.0"\n'], (
        "only the unprotected fence may reach the callback"
    )
    assert updated == f"{protected}\n{_toml_fence('2.0.0')}", (
        "the protected fence must still be copied verbatim"
    )


@st.composite
def _mixed_fence_documents(draw: st.DrawFn) -> tuple[str, str, list[str]]:
    """Return a mixed document, its exact expected output, and protected slices."""
    protected_count = draw(st.integers(min_value=1, max_value=3))
    unprotected_count = draw(st.integers(min_value=1, max_value=3))
    flags = [True] * protected_count + [False] * unprotected_count
    shuffled = draw(st.permutations(flags))
    ending = draw(st.sampled_from(["\n", "\r\n"]))
    opener = draw(st.sampled_from(["```toml", "~~~toml"]))
    closer = opener[0] * draw(st.integers(min_value=3, max_value=5))
    segments: list[str] = []
    expected_segments: list[str] = []
    protected_segments: list[str] = []
    for is_protected in shuffled:
        fence = (
            f"{opener}{ending}[dependencies]{ending}"
            f'alpha = "0.1.0"{ending}{closer}{ending}'
        )
        marker = f"{MARKER}{ending}" if is_protected else ""
        segment = f"{marker}{fence}{ending}"
        segments.append(segment)
        if is_protected:
            protected_segments.append(f"{marker}{fence}")
            expected_segments.append(segment)
        else:
            expected_fence = (
                f"{opener}{ending}[dependencies]{ending}"
                f'alpha = "2.0.0"{ending}{closer}{ending}'
            )
            expected_segments.append(f"{expected_fence}{ending}")
    return "".join(segments), "".join(expected_segments), protected_segments


@given(document=_mixed_fence_documents())
def test_protected_fences_are_unchanged_in_mixed_documents(
    document: tuple[str, str, list[str]],
) -> None:
    """Mixed documents render exactly, with every protected slice unchanged."""
    text, expected, protected_segments = document

    updated, changed = _rewrite(text)

    assert changed is True, "at least one unprotected fence must change"
    assert updated == expected, "the complete mixed document must render exactly"
    for segment in protected_segments:
        assert segment in updated, (
            "each protected marker and fence must appear byte-for-byte"
        )
    assert updated.count('alpha = "0.1.0"') == len(protected_segments), (
        "every protected fence must keep its original version"
    )
