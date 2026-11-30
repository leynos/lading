"""Unit tests for Cargo command rewriting in documentation fences.

The rewriter is a span editor, so these tests pin three contracts: only an
eligible version substring changes, an unrecognized command keeps every byte,
and the change flag is semantic rather than a text comparison.
"""

import typing as typ

import pytest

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


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "$ cargo add alpha@1.0.0\n",
            "$ cargo add alpha@2.0.0\n",
            id="prompt-add",
        ),
        pytest.param(
            "cargo install alpha --version 1.0.0\n",
            "cargo install alpha --version 2.0.0\n",
            id="install-version",
        ),
        pytest.param(
            "cargo install alpha --vers 1.0.0\n",
            "cargo install alpha --vers 2.0.0\n",
            id="install-vers",
        ),
        pytest.param(
            "cargo binstall alpha@1.0.0\n",
            "cargo binstall alpha@2.0.0\n",
            id="binstall-attached",
        ),
        pytest.param(
            "cargo +nightly add alpha@^1.0.0\n",
            "cargo +nightly add alpha@^2.0.0\n",
            id="toolchain-and-caret",
        ),
        pytest.param(
            'cargo add "alpha@~1.0.0"\n',
            'cargo add "alpha@~2.0.0"\n',
            id="double-quoted-tilde",
        ),
        pytest.param(
            "cargo add 'alpha@=1.0.0'\n",
            "cargo add 'alpha@=2.0.0'\n",
            id="single-quoted-equals",
        ),
        pytest.param(
            'cargo install "alpha" --version "1.0.0"\n',
            'cargo install "alpha" --version "2.0.0"\n',
            id="quoted-flag-value",
        ),
        pytest.param(
            "cargo install alpha '--version' 1.0.0\n",
            "cargo install alpha '--version' 2.0.0\n",
            id="quoted-flag-name",
        ),
        pytest.param(
            "cargo install alpha --version '>=1'\n",
            "cargo install alpha --version '>=2.0.0'\n",
            id="greater-or-equal-comparator",
        ),
        pytest.param(
            "cargo add 'alpha@>=1'\n",
            "cargo add 'alpha@>=2.0.0'\n",
            id="attached-greater-or-equal-comparator",
        ),
        pytest.param(
            "cargo add alpha@1.0.0 > install.log\n",
            "cargo add alpha@2.0.0 > install.log\n",
            id="spaced-redirection",
        ),
        pytest.param(
            'cargo install beta --ro"ot" /tmp alpha@1.0.0\n',
            'cargo install beta --ro"ot" /tmp alpha@2.0.0\n',
            id="mixed-quote-option",
        ),
        pytest.param(
            "cargo add alpha@1.0.0&\n",
            "cargo add alpha@2.0.0&\n",
            id="background-operator",
        ),
        pytest.param(
            "cargo binstall alpha --target x86_64-unknown-linux-gnu --version 1.0.0\n",
            "cargo binstall alpha --target x86_64-unknown-linux-gnu --version 2.0.0\n",
            id="binstall-target-alias",
        ),
        pytest.param(
            "cargo install alpha --version 1.0.0 2>/dev/null\n",
            "cargo install alpha --version 2.0.0 2>/dev/null\n",
            id="descriptor-redirection",
        ),
        pytest.param(
            "cargo add alpha@1.0.0>install.log\n",
            "cargo add alpha@2.0.0>install.log\n",
            id="attached-redirection",
        ),
        pytest.param(
            "cargo install alpha --version 1.0.0 --\n",
            "cargo install alpha --version 2.0.0 --\n",
            id="terminator-with-one-positional",
        ),
        pytest.param(
            "cargo install --version 1.0.0 -- alpha\n",
            "cargo install --version 2.0.0 -- alpha\n",
            id="positional-after-terminator",
        ),
        pytest.param(
            "cargo add beta@1.0.0 alpha@1.0.0\n",
            "cargo add beta@1.0.0 alpha@2.0.0\n",
            id="mixed-positionals",
        ),
        pytest.param(
            "cargo add alpha@1.0.0 beta@1.0.0\n",
            "cargo add alpha@2.0.0 beta@1.0.0\n",
            id="several-positionals",
        ),
    ],
)
def test_rewrite_recognised_command_forms(body: str, expected: str) -> None:
    """Each ticket form is rewritten while the surrounding command is kept."""
    updated, changed = _rewrite(_fence(body))

    assert changed is True, f"the command must be rewritten: {body!r}"
    assert updated == _fence(expected), updated


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("cargo add beta@1.0.0\n", id="non-target"),
        pytest.param("cargo build --release\n", id="other-command"),
        pytest.param("cargo add alpha@latest\n", id="latest"),
        pytest.param("cargo add 'alpha@*'\n", id="star"),
        pytest.param("cargo binstall 'alpha@>=1, <2'\n", id="compound-range"),
        pytest.param(
            "cargo install alpha beta --version 1.0.0\n",
            id="version-with-two-positionals",
        ),
        pytest.param("cargo add --version=1.0.0 alpha\n", id="attached-flag-value"),
        pytest.param(
            "CARGO_TERM_COLOR=always cargo add alpha@1.0.0\n",
            id="environment-prefix",
        ),
        pytest.param("sudo cargo add alpha@1.0.0\n", id="sudo"),
        pytest.param("cargo-binstall alpha@1.0.0\n", id="standalone-executable"),
        pytest.param('cargo add al"pha@1.0.0"\n', id="embedded-quote"),
        pytest.param("cargo add alpha@1.0.0\\\n", id="escaped-token"),
        pytest.param(
            "cargo install alpha --version '${VERSION:-1.0.0}'\n",
            id="shell-parameter-expansion",
        ),
        pytest.param(
            "cargo add 'alpha@${VERSION:-1.0.0}'\n",
            id="attached-shell-expansion",
        ),
        pytest.param(
            "cargo add 'alpha@1.0.0<install.log'\n",
            id="quoted-redirection",
        ),
        pytest.param(
            "cargo install alpha --version 1.0.0 -- beta\n",
            id="shared-flag-with-two-positionals",
        ),
        pytest.param(
            "cargo install alpha --version >=1\n",
            id="unquoted-comparator-is-redirection",
        ),
        pytest.param(
            "cargo add alpha@>=1\n",
            id="unquoted-attached-comparator-is-redirection",
        ),
    ],
)
def test_unrecognized_or_unsafe_commands_are_unchanged(body: str) -> None:
    """A command the pass cannot classify confidently keeps every byte."""
    updated, changed = _rewrite(_fence(body))

    assert changed is False, f"the command must not be rewritten: {body!r}"
    assert updated == _fence(body), updated


def test_prose_and_inline_code_are_not_commands() -> None:
    """Prose and inline code outside a configured fence are left alone."""
    markdown = (
        "# Guide\n\n"
        "Pin at least 1.0.0 when you depend on it.\n\n"
        "Run `cargo add alpha@1.0.0` in your shell.\n"
    )

    updated, changed = _rewrite(markdown)

    assert changed is False, "only fenced command content may be rewritten"
    assert updated == markdown, "prose and inline code must stay byte-identical"


def test_languages_match_case_insensitively_and_allow_extra_info_words() -> None:
    """A fence's first info word selects the pass; later words are ignored."""
    markdown = _fence("cargo add alpha@1.0.0\n", "CoNsOlE title=example\n")

    updated, changed = _rewrite(markdown, languages=("console",))

    assert changed is True, "the language match must ignore case"
    assert "alpha@2.0.0" in updated, updated


def test_an_unconfigured_language_is_unchanged() -> None:
    """A command in a fence whose language is not configured keeps its version."""
    markdown = _fence("cargo add alpha@1.0.0\n", "bash")

    updated, changed = _rewrite(markdown, languages=("console",))

    assert changed is False, "only configured languages may be scanned"
    assert updated == markdown, updated


def test_only_the_version_substring_changes() -> None:
    """Quoting, spacing, comments, and surrounding text survive an edit."""
    body = (
        "  cargo   add   'alpha@1.0.0'   # pin the workspace crate\n"
        "cargo install alpha --version 1.0.0  # and the binary\n"
    )

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "both commands must be rewritten"
    assert updated == _fence(
        "  cargo   add   'alpha@2.0.0'   # pin the workspace crate\n"
        "cargo install alpha --version 2.0.0  # and the binary\n"
    ), updated


def test_line_continuations_and_chained_commands_are_rewritten() -> None:
    """A continued command and each half of a chained command are eligible."""
    body = (
        "cargo install alpha \\\n"
        "  --version 1.0.0 \\\n"
        "  --locked\n"
        "cargo add beta@1.0.0 && cargo add alpha@1.0.0\n"
        "cargo add alpha@1.0.0; cargo add beta@1.0.0 || true\n"
    )

    updated, changed = _rewrite(_fence(body), targets=("alpha", "beta"))

    assert changed is True, "every chained command must be classified separately"
    assert updated == _fence(
        "cargo install alpha \\\n"
        "  --version 2.0.0 \\\n"
        "  --locked\n"
        "cargo add beta@2.0.0 && cargo add alpha@2.0.0\n"
        "cargo add alpha@2.0.0; cargo add beta@2.0.0 || true\n"
    ), updated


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


def test_a_single_positional_with_both_version_forms_keeps_the_flag() -> None:
    """The attached version wins; the flag value is not rewritten twice."""
    body = "cargo install alpha@1.0.0 --version 1.0.0\n"

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the attached version must be rewritten"
    assert updated == _fence("cargo install alpha@2.0.0 --version 1.0.0\n"), (
        "the flag value must stay untouched when an attached version exists"
    )


def test_option_values_are_not_mistaken_for_crate_specifications() -> None:
    """A value-taking option consumes the following token before classification."""
    body = (
        "cargo add --features extra alpha@1.0.0\n"
        "cargo install --root /tmp/tools alpha --version 1.0.0\n"
        "cargo binstall --log-level info alpha@1.0.0\n"
    )

    updated, changed = _rewrite(_fence(body))

    assert changed is True, "the positional crate specifications must be found"
    assert updated == _fence(
        "cargo add --features extra alpha@2.0.0\n"
        "cargo install --root /tmp/tools alpha --version 2.0.0\n"
        "cargo binstall --log-level info alpha@2.0.0\n"
    ), updated


def test_a_value_already_at_the_target_reports_no_change() -> None:
    """The change flag records an applied edit, not a differing result."""
    markdown = _fence("cargo add alpha@2.0.0\n")

    updated, changed = _rewrite(markdown, version="2.0.0")

    assert changed is False, "an already-current version is not a change"
    assert updated == markdown, "the fence must be byte-identical"


def test_rewriting_twice_is_idempotent() -> None:
    """A second pass over rewritten text reports no change."""
    markdown = _fence("cargo add alpha@1.0.0\ncargo install alpha --version 1.0.0\n")

    once, changed = _rewrite(markdown)
    twice, changed_again = _rewrite(once)

    assert changed is True, "the first pass must rewrite both commands"
    assert changed_again is False, "the second pass must find nothing to change"
    assert twice == once, "the second pass must return the text it was given"


def test_no_languages_or_targets_is_a_no_op() -> None:
    """An empty configuration returns the input object unchanged."""
    markdown = _fence("cargo add alpha@1.0.0\n")

    assert _rewrite(markdown, languages=()) == (markdown, False), (
        "no configured language must skip the pass"
    )
    assert _rewrite(markdown, targets=()) == (markdown, False), (
        "no target crate must skip the pass"
    )


def test_the_whole_document_is_preserved_except_command_versions(
    snapshot: SnapshotAssertion,
) -> None:
    """Prose, a TOML fence, a console fence, and an untouched shell fence coexist."""
    markdown = (
        "# Install\n\n"
        "Pin at least 1.0.0 in prose. This is not a command.\n\n"
        '```toml\n[dependencies]\nalpha = "1.0.0"\n```\n\n'
        "```console\n$ cargo add alpha@1.0.0\n```\n\n"
        "```bash\ncargo add alpha@1.0.0\n```\n"
    )

    updated, changed = _rewrite(markdown, languages=("console",))

    assert changed is True, "the console command must be rewritten"
    assert updated == snapshot, "only the configured console fence may change"
    assert "```bash\ncargo add alpha@1.0.0\n```" in updated, (
        "the unconfigured bash fence must keep its version"
    )
    assert 'alpha = "1.0.0"' in updated, "the TOML fence must keep its version"
