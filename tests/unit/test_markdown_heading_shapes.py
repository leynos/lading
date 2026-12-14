"""Contract tests for the shape detector behind the heading contract.

``tests/helpers/markdown_numeric_headings.py`` decides whether a digit-led ATX
heading is the manufactured defect or a legitimate numbered section. These
tests hold that decision to the linter's own reading: fenced code, HTML
comments, block quotes, and list containers each hide or expose a candidate.

The repository-wide scan and the file-selection helpers are covered by
``tests/unit/test_markdown_heading_files.py``.
"""

import pytest

from tests.helpers.markdown_numeric_headings import numbered_section_violations


@pytest.mark.parametrize(
    "text",
    [
        "1. Overview",
        "4a. Title",
        "1.2. Step",
        "7.6.5. Caller",
        "11) References",
        "0.1: command.run_sync",
        "7.1 A bounded policy",
        "5.2-5.4 Adopt the abstraction",
        "2026-11-22: Issue #256 artefact layout",
    ],
)
def test_numbered_section_shapes_are_accepted(text: str) -> None:
    """Every numbered form the repository uses is not a violation."""
    lines = ["# Document", "", f"## {text}", "", "Prose."]

    assert not numbered_section_violations(lines), (
        f"{text!r} is a legitimate numbered heading"
    )


@pytest.mark.parametrize(
    "text",
    ["252)).", "358 and open", "252) and then more text"],
)
def test_unnumbered_digit_headings_are_violations(text: str) -> None:
    """A stray bracketed issue number is not a numbered section."""
    lines = ["# Document", "", f"## {text}", "", "Prose."]

    assert numbered_section_violations(lines) == [(3, f"## {text}")], (
        f"{text!r} must be reported as a manufactured heading"
    )


def test_a_digit_heading_after_prose_is_a_violation() -> None:
    """The defect shape: a wrap leaves ``# 252)`` at the start of a line."""
    lines = [
        "# Document",
        "",
        "Compiler-cache instrumentation is opt-in (issue",
        "# 252)). See the user guide.",
    ]

    assert numbered_section_violations(lines) == [
        (4, "# 252)). See the user guide."),
    ], "a digit-led heading following prose must be reported"


def test_a_digit_heading_after_a_blank_line_is_still_a_violation() -> None:
    """A stray heading does not become legitimate by gaining a blank line."""
    lines = ["# Document", "", "# 252)). See the user guide.", ""]

    assert numbered_section_violations(lines) == [
        (3, "# 252)). See the user guide.")
    ], "the numbered-section shape, not the blank line, decides"


def test_a_heading_on_the_first_line_is_checked_against_the_shape() -> None:
    """The first line counts as following a blank line."""
    assert numbered_section_violations(["# 252))."]) == [(1, "# 252)).")], (
        "a digit-led first line must still match a numbered shape"
    )


@pytest.mark.parametrize(
    "fence",
    ["```plaintext", "~~~text", "````markdown"],
    ids=["backticks", "tildes", "long-backticks"],
)
def test_digit_lines_inside_a_fence_are_ignored(fence: str) -> None:
    """Fenced code may begin a line with a digit-led heading."""
    closer = fence[:3]
    lines = ["# Document", "", fence, "# 358 and open", "# 252)).", closer, ""]

    assert not numbered_section_violations(lines), (
        f"{fence!r} content is code, not headings"
    )


def test_an_unterminated_fence_hides_everything_after_it() -> None:
    """An unclosed fence runs to the end, as CommonMark specifies."""
    lines = ["# Document", "", "```bash", "# 1. not a heading", "# 252))."]

    assert not numbered_section_violations(lines), (
        "an unclosed fence consumes the remainder"
    )


def test_scanning_resumes_after_a_list_contained_fence_closes() -> None:
    """A closing delimiter inside a list item ends only its own fence.

    The four-space closing delimiter belongs to the two-column list item, so
    the fence ends there and the malformed heading after it is still reported.
    Treating that closer as part of the fence would hide the defect.
    """
    lines = [
        "# Document",
        "",
        "- ```text",
        "  sample",
        "    ```",
        "",
        "# 252)). Tail.",
    ]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the fence ends with its list item, not after the following heading"
    )


def test_a_blank_quote_line_counts_as_blank_above_a_heading() -> None:
    """A bare ``>`` continues a quote without adding a line of content."""
    lines = ["> Prose.", ">", "> ## 1. Overview"]

    assert not numbered_section_violations(lines), (
        "MD022 reads the bare marker as the blank line above the heading"
    )


def test_quoted_prose_above_a_quoted_heading_is_still_prose() -> None:
    """Removing the markers must not turn a prose line into a blank one."""
    lines = ["# Document", "", "> Prose.", "> ## 252)). Tail."]

    assert numbered_section_violations(lines) == [(4, "> ## 252)). Tail.")], (
        "a heading directly below quoted prose follows prose"
    )


def test_a_heading_inside_a_nested_list_item_is_reported() -> None:
    """Indentation relative to the list item does not protect the defect.

    Markdown reads the four-space line as list content, not as top-level code,
    so the linter still sees a heading there.
    """
    lines = [
        "# Document",
        "",
        "- Item",
        "  - Nested item",
        "",
        "    Prose (issue",
        "    # 252)). Tail.",
    ]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the heading is read relative to its list item"
    )


def test_four_space_indented_top_level_code_is_not_a_heading() -> None:
    """An indented code block outside a list is not what the linter reads."""
    lines = ["# Document", "", "    # 252)). Tail.", ""]

    assert not numbered_section_violations(lines), (
        "four spaces at the top level make code, not a heading"
    )


def test_a_wrapped_list_item_continuation_is_reported() -> None:
    """The reachable list form: a wrapped item continues on an indented line.

    ``mdtablefix`` wraps list items too, so a bare reference inside one can be
    left at the start of the continuation line, which the linter reads as a
    heading.
    """
    lines = ["# Document", "", "- Item (issue", "  # 252)). Tail."]

    assert numbered_section_violations(lines) == [(4, "# 252)). Tail.")], (
        "a wrapped list item can manufacture the heading too"
    )


def test_a_sibling_item_ends_the_comment_of_the_first() -> None:
    """A new item at the owner's column closes the comment, as CommonMark does."""
    lines = ["- First", "  <!--", "- Second", "  # 252))."]

    assert numbered_section_violations(lines) == [(4, "# 252)).")], (
        "the second item is outside the first item's comment"
    )


def test_a_comment_can_open_on_the_list_marker_line() -> None:
    """``- <!--`` opens a comment inside the item; its lines are commented out."""
    lines = ["- <!--", "  # 252)).", "  -->"]

    assert not numbered_section_violations(lines), (
        "the heading is inside an HTML block that a list marker introduced"
    )


def test_a_fence_opener_establishes_the_list_item_for_later_lines() -> None:
    """A list item opened by a fence still encloses the lines after the fence."""
    lines = ["- ```text", "  sample", "  ```", "", "    # 252))."]

    assert numbered_section_violations(lines) == [(5, "# 252)).")], (
        "the heading after the fence is read inside the item the opener began"
    )


def test_a_comment_inside_a_block_quote_ends_with_the_quote() -> None:
    """An HTML block ends with its containing block, even without ``-->``."""
    lines = ["# Document", "", "> <!--", ">", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(6, "# 252)). Tail.")], (
        "the comment cannot outlive the quote that contains it"
    )


def test_backticks_inside_a_comment_do_not_open_a_fence() -> None:
    """Comment content is not Markdown, so a fence cannot hide the rest."""
    lines = ["# Document", "", "<!--", "```", "-->", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the fence must not consume the document from inside a comment"
    )


def test_a_linked_reference_continuation_is_accepted() -> None:
    """The remedy shape begins with ``[``, which is not a heading."""
    lines = [
        "# Document",
        "",
        "Compiler-cache instrumentation is opt-in (issue",
        "[#252](https://github.com/leynos/lading/issues/252)). See the guide.",
    ]

    assert not numbered_section_violations(lines), (
        "a linked reference cannot become a heading"
    )


def test_a_heading_inside_an_html_comment_is_ignored() -> None:
    """A commented-out heading is raw HTML, not what the renderer sees."""
    lines = ["# Document", "", "<!--", "# 1. Draft", "# 252)).", "-->", ""]

    assert not numbered_section_violations(lines), (
        "an HTML comment hides its contents from the linter"
    )


def test_a_defect_after_an_html_comment_is_reported() -> None:
    """Comment tracking resumes once the closing delimiter is read."""
    lines = ["# Document", "", "<!--", "# 1. Draft", "-->", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the heading after the comment is not hidden by it"
    )


def test_the_first_line_outside_a_quoted_comment_is_examined() -> None:
    """An unterminated comment ends with its quote, so the next line counts."""
    lines = ["# Document", "> <!--", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(3, "# 252)). Tail.")], (
        "leaving the comment's container ends the comment on that line"
    )


def test_a_comment_indented_inside_a_list_item_is_recognised() -> None:
    """A list item's content is four spaces in, but still an HTML block."""
    lines = [
        "# Document",
        "",
        "- Item",
        "",
        "    <!--",
        "    # 1. Draft",
        "    -->",
        "",
        "# 252)). Real.",
    ]

    assert numbered_section_violations(lines) == [(9, "# 252)). Real.")], (
        "the commented line is hidden and the real defect is reported"
    )


def test_a_list_owned_comment_ends_when_its_item_ends() -> None:
    """An unclosed comment inside a list item does not outlive the item."""
    lines = ["# Document", "", "- Item", "", "  <!--", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(7, "# 252)). Tail.")], (
        "the unindented heading is outside the list item that owned the comment"
    )


def test_a_comment_spans_deeper_items_within_its_own_item() -> None:
    """A nested item is still inside the outer item that owns the comment.

    ``markdownlint`` reports no heading here: the comment opened in ``- Outer``
    still covers the deeper ``- Inner`` item, so its digit-led line is commented
    content rather than a heading.
    """
    lines = [
        "# Document",
        "",
        "- Outer",
        "  <!--",
        "  # 1. Draft",
        "",
        "  - Inner",
        "    # 252)). Tail.",
    ]

    assert not numbered_section_violations(lines), (
        "the comment spans the whole outer item, nested items included"
    )


def test_a_list_marker_inside_a_comment_does_not_end_it() -> None:
    """A list marker in a comment is comment text, not a new list item."""
    lines = ["# Document", "", "<!--", "- item", "# 1. Draft", "-->", ""]

    assert not numbered_section_violations(lines), (
        "the marker must not shrink the comment's container"
    )


def test_a_defect_after_a_comment_with_a_list_marker_is_reported() -> None:
    """Closing the comment restores heading detection below it."""
    lines = [
        "# Document",
        "",
        "<!--",
        "- item",
        "# 1. Draft",
        "-->",
        "",
        "# 252)). Tail.",
    ]

    assert numbered_section_violations(lines) == [(8, "# 252)). Tail.")], (
        "the real heading after the comment is reported"
    )


def test_a_one_line_html_comment_does_not_hide_later_lines() -> None:
    """A comment opened and closed on one line ends there."""
    lines = ["# Document", "", "<!-- note -->", "", "# 252)). Tail."]

    assert numbered_section_violations(lines) == [(5, "# 252)). Tail.")], (
        "a closed comment must not extend past its own line"
    )


def test_an_unterminated_html_comment_hides_the_remainder() -> None:
    """An unclosed comment runs to the end, as CommonMark specifies."""
    lines = ["# Document", "", "<!--", "# 252)). Tail."]

    assert not numbered_section_violations(lines), (
        "an unclosed comment consumes the remainder"
    )
