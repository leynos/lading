"""Shell-structure tests for the Cargo command documentation rewriter.

These tests cover comments, here-documents, redirections, background
operators, continuations, quoting, and terminator handling. The recognized and
excluded command matrices live in :mod:`tests.unit.test_bump_commands`.
"""

import typing as typ

from lading.commands import bump_commands

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


def _fence(body: str, language: str = "console") -> str:
    """Return ``body`` wrapped in a fenced code block."""
    return f"```{language}\n{body}```\n"


def _rewrite(
    markdown: str,
    *,
    targets: tuple[str, ...] = ("alpha",),
    version: str = "2.0.0",
    languages: tuple[str, ...] = ("console",),
) -> tuple[str, bool]:
    """Rewrite ``markdown`` for the supplied targets and languages."""
    return bump_commands.rewrite_markdown_command_fences(
        markdown, set(targets), version, languages
    )


def test_a_comment_is_not_a_command() -> None:
    """A comment line and tokens after a comment keep their versions."""
    body = "# cargo add alpha@1.0.0\ncargo add alpha@1.0.0 # was 0.9.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the executable command must be rewritten"
    assert updated == _fence(
        "# cargo add alpha@1.0.0\ncargo add alpha@2.0.0 # was 0.9.0\n"
    ), updated


def test_a_trailing_blank_line_survives_a_command_rewrite(
    snapshot: SnapshotAssertion,
) -> None:
    """The shared fence reconstruction keeps a blank line before the closer."""
    markdown = "```console\ncargo add alpha@1.0.0\n\n```\n"

    updated, changed = _rewrite(markdown)

    assert changed is True, "the command must be rewritten"
    assert updated == snapshot, "the rewritten fence drifted from its snapshot"
    assert updated.endswith("\n\n```\n"), "the blank line before the closer is gone"


def test_a_here_document_fence_is_left_unchanged() -> None:
    """A here-document body is literal data, not shell commands."""
    markdown = "```console\ncat <<'EXPECTED'\ncargo add alpha@1.0.0\nEXPECTED\n```\n"

    updated, changed = _rewrite(markdown)

    assert changed is False, "a here-document body must not be rewritten"
    assert updated == markdown, "the literal body must be byte-identical"


def test_a_redirection_target_is_not_a_crate_specification() -> None:
    """The operand of ``>`` is a filename, not a package to install."""
    markdown = _fence("cargo install beta > alpha@1.0.0\n")

    updated, changed = _rewrite(markdown)

    assert changed is False, "a redirection target must not be rewritten"
    assert updated == markdown, "the redirection must be byte-identical"


def test_an_escaped_option_name_value_is_not_a_crate_specification() -> None:
    r"""Shell backslash removal makes ``--ro\ot`` the ``--root`` option."""
    markdown = _fence("cargo install beta --ro\\ot alpha@1.0.0\n")

    updated, changed = _rewrite(markdown)

    assert changed is False, "the directory operand must not be rewritten"
    assert updated == markdown, "the command must be byte-identical"


def test_an_attached_continuation_joins_the_next_word() -> None:
    """A continued word becomes one non-target crate name."""
    body = "cargo install other\\\nalpha --version 1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is False, "the joined crate is not a target"
    assert updated == _fence(body), "the text must be byte-identical"


def test_a_continuation_does_not_join_a_shell_operator() -> None:
    """A pending word is flushed before a separator on the next line."""
    body = "echo text\\\n; cargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the cargo command after the separator is recognised"
    assert updated == _fence("echo text\\\n; cargo add alpha@2.0.0\n"), updated


def test_a_pending_continued_word_at_end_of_input_is_preserved() -> None:
    """A final continued word still counts as a positional crate."""
    body = "cargo install --version 1.0.0 alpha beta\\\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is False, "two positionals make the shared flag ambiguous"
    assert updated == _fence(body), "the text must be byte-identical"


def test_an_option_value_after_a_redirection_is_consumed() -> None:
    """A redirection between an option and its value is skipped."""
    body = "cargo install alpha --version 1.0.0 --root >build.log cache@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the version flag must still be found"
    assert updated == _fence(
        "cargo install alpha --version 2.0.0 --root >build.log cache@1.0.0\n"
    ), updated


def test_a_quoted_operator_does_not_hide_a_second_positional() -> None:
    """A quoted ``>`` is a literal value, so ``beta`` remains a positional."""
    markdown = _fence("cargo install alpha --version 1.0.0 --root '>' beta\n")

    updated, changed = _rewrite(markdown)

    assert changed is False, "two positionals make the shared flag ambiguous"
    assert updated == markdown, "the command must be byte-identical"


def test_an_escaped_operator_does_not_hide_a_second_positional() -> None:
    """An escaped ``>`` is a literal value, so ``beta`` remains a positional."""
    markdown = _fence("cargo install alpha --version 1.0.0 --root \\> beta\n")

    updated, changed = _rewrite(markdown)

    assert changed is False, "two positionals make the shared flag ambiguous"
    assert updated == markdown, "the command must be byte-identical"


def test_an_escaped_operator_value_is_not_a_crate() -> None:
    """The escaped ``>`` option value is consumed."""
    markdown = _fence("cargo install alpha --version 1.0.0 --root \\>\n")

    updated, changed = _rewrite(markdown)

    assert changed is True, "the single positional target still allows the flag"
    assert updated == _fence("cargo install alpha --version 2.0.0 --root \\>\n"), (
        updated
    )


def test_a_quoted_operator_value_is_not_a_crate() -> None:
    """The literal ``>`` option value is consumed, and ``beta`` is a positional."""
    markdown = _fence("cargo install alpha --version 1.0.0 --root '>'\n")

    updated, changed = _rewrite(markdown)

    assert changed is True, "the single positional target still allows the flag"
    assert updated == _fence("cargo install alpha --version 2.0.0 --root '>'\n"), (
        updated
    )


def test_a_redirection_target_is_not_an_option_value_crate() -> None:
    """The value after a skipped redirection is the option operand, not a crate."""
    body = "cargo install beta --root >build.log alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is False, "alpha is the root value, not a target crate"
    assert updated == _fence(body), "the text must be byte-identical"


def test_a_blank_line_after_an_attached_continuation_flushes_the_word() -> None:
    """A pending continued word does not leak into the next command."""
    body = "printf x\\\n\ncargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the cargo command starts a new logical line"
    assert updated == _fence("printf x\\\n\ncargo add alpha@2.0.0\n"), updated


def test_a_blank_line_after_a_continuation_starts_a_new_command() -> None:
    """A continuation joins one physical break, not a following blank line."""
    body = "echo setup \\\n\ncargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the cargo command starts a new logical line"
    assert updated == _fence("echo setup \\\n\ncargo add alpha@2.0.0\n"), updated


def test_a_mixed_quote_option_value_is_not_a_crate_specification() -> None:
    """Quote removal makes ``--ro"ot"`` the value-taking ``--root`` option."""
    markdown = _fence('cargo install beta --ro"ot" alpha@1.0.0\n')

    updated, changed = _rewrite(markdown)

    assert changed is False, "the directory operand must not be rewritten"
    assert updated == markdown, "the command must be byte-identical"


def test_an_attached_continuation_keeps_the_next_line_in_the_command() -> None:
    """A backslash attached to a word still continues the shell line."""
    body = "echo prefix\\\ncargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is False, "the joined command does not start with cargo"
    assert updated == _fence(body), "the text must be byte-identical"


def test_an_escaped_backslash_does_not_continue_the_line() -> None:
    """An even number of trailing backslashes ends the shell line."""
    body = "echo prefix\\\\\ncargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the next line is a separate cargo command"
    assert updated == _fence("echo prefix\\\\\ncargo add alpha@2.0.0\n"), updated


def test_binstall_value_options_are_not_crate_specifications(
    snapshot: SnapshotAssertion,
) -> None:
    """``--features`` and ``--rev`` consume their values before classification."""
    body = (
        "cargo binstall alpha --version 1.0.0 --features default\n"
        "cargo binstall beta --git URL --rev alpha@1.0.0\n"
    )

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the first command must be rewritten"
    assert updated == snapshot, "the rewritten commands drifted from their snapshot"
    assert "cargo binstall beta --git URL --rev alpha@1.0.0" in updated, (
        "the git revision must not be treated as a crate"
    )


def test_an_apostrophe_in_a_comment_does_not_swallow_the_next_command() -> None:
    """A comment ends at the physical line even when it contains an apostrophe."""
    body = "# user's note\ncargo add alpha@1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the command after the comment must be rewritten"
    assert updated == _fence("# user's note\ncargo add alpha@2.0.0\n"), updated


def test_attached_versions_after_the_terminator_are_unchanged() -> None:
    """A positional after ``--`` counts but is never edited itself."""
    body = "cargo add alpha@1.0.0 -- beta@1.0.0\n"

    updated, changed = _rewrite(_fence(body), targets=("alpha", "beta"))

    assert changed is True, "the version before ``--`` must be rewritten"
    assert updated == _fence("cargo add alpha@2.0.0 -- beta@1.0.0\n"), (
        "the post-terminator crate must keep its version"
    )


def test_tokens_after_the_option_terminator_are_unchanged() -> None:
    """Everything after ``--`` is left to the command's own parser."""
    body = "cargo add -- alpha@1.0.0\ncargo add alpha@1.0.0 -- --version 1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "only the version before ``--`` may change"
    assert updated == _fence(
        "cargo add -- alpha@1.0.0\ncargo add alpha@2.0.0 -- --version 1.0.0\n"
    ), updated
