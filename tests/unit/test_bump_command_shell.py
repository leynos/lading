"""Shell-structure tests for the Cargo command documentation rewriter.

These tests cover comments, here-documents, substitutions, redirections,
background operators, continuations, quoting, and terminator handling. The
recognized and excluded command matrices live in
:mod:`tests.unit.test_bump_commands`.
"""

import typing as typ

import pytest

from tests.helpers.command_rewrite import fence as _fence
from tests.helpers.command_rewrite import rewrite as _rewrite

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

_UNCHANGED_COMMANDS = [
    pytest.param(
        "cargo install beta --root $(printf %s alpha@1.0.0 )\n",
        id="command-substitution",
    ),
    pytest.param(
        "cargo install beta --root `printf %s alpha@1.0.0`\n",
        id="backtick-substitution",
    ),
    pytest.param(
        "cat <<'EXPECTED'\ncargo add alpha@1.0.0\nEXPECTED\n",
        id="here-document",
    ),
    pytest.param(
        "cargo install beta > alpha@1.0.0\n",
        id="redirection-target",
    ),
    pytest.param(
        "cargo install beta --ro\\ot alpha@1.0.0\n",
        id="escaped-option-name",
    ),
    pytest.param(
        "cargo install other\\\nalpha --version 1.0.0\n",
        id="attached-continuation-joins",
    ),
    pytest.param(
        "cargo install --version 1.0.0 alpha beta\\\n",
        id="pending-word-at-end",
    ),
    pytest.param(
        "cargo add --package alpha@1.0.0\n",
        id="optional-package",
    ),
    pytest.param(
        "cargo install alpha --version 1.0.0 --root '>' beta\n",
        id="quoted-operator-second-positional",
    ),
    pytest.param(
        "cargo install alpha --version 1.0.0 --root \\> beta\n",
        id="escaped-operator-second-positional",
    ),
    pytest.param(
        "cargo install beta --root >build.log alpha@1.0.0\n",
        id="redirection-value-is-operand",
    ),
    pytest.param(
        'cargo install beta --ro"ot" alpha@1.0.0\n',
        id="mixed-quote-option",
    ),
    pytest.param(
        "echo prefix\\\ncargo add alpha@1.0.0\n",
        id="attached-continuation-word",
    ),
]

_REWRITTEN_COMMANDS = [
    pytest.param(
        "# cargo add alpha@1.0.0\ncargo add alpha@1.0.0 # was 0.9.0\n",
        "# cargo add alpha@1.0.0\ncargo add alpha@2.0.0 # was 0.9.0\n",
        id="comment",
    ),
    pytest.param(
        "echo text\\\n; cargo add alpha@1.0.0\n",
        "echo text\\\n; cargo add alpha@2.0.0\n",
        id="continuation-before-operator",
    ),
    pytest.param(
        "cargo install alpha --version 1.0.0 --root >build.log cache@1.0.0\n",
        "cargo install alpha --version 2.0.0 --root >build.log cache@1.0.0\n",
        id="redirection-before-option-value",
    ),
    pytest.param(
        "cargo install alpha --bin --version 1.0.0\n",
        "cargo install alpha --bin --version 2.0.0\n",
        id="optional-option-no-operand",
    ),
    pytest.param(
        "cargo install alpha --bin tool --version 1.0.0\n",
        "cargo install alpha --bin tool --version 2.0.0\n",
        id="optional-option-operand",
    ),
    pytest.param(
        "cargo install alpha --version 1.0.0 --root \\>\n",
        "cargo install alpha --version 2.0.0 --root \\>\n",
        id="escaped-operator-value",
    ),
    pytest.param(
        "cargo install alpha --version 1.0.0 --root '>'\n",
        "cargo install alpha --version 2.0.0 --root '>'\n",
        id="quoted-operator-value",
    ),
    pytest.param(
        "printf x\\\n\ncargo add alpha@1.0.0\n",
        "printf x\\\n\ncargo add alpha@2.0.0\n",
        id="blank-line-after-attached-continuation",
    ),
    pytest.param(
        "echo setup \\\n\ncargo add alpha@1.0.0\n",
        "echo setup \\\n\ncargo add alpha@2.0.0\n",
        id="blank-line-after-continuation",
    ),
    pytest.param(
        "echo prefix\\\\\ncargo add alpha@1.0.0\n",
        "echo prefix\\\\\ncargo add alpha@2.0.0\n",
        id="escaped-backslash",
    ),
    pytest.param(
        "# user's note\ncargo add alpha@1.0.0\n",
        "# user's note\ncargo add alpha@2.0.0\n",
        id="comment-apostrophe",
    ),
    pytest.param(
        "cargo add alpha@1.0.0 -- beta@1.0.0\n",
        "cargo add alpha@2.0.0 -- beta@1.0.0\n",
        id="attached-after-terminator",
    ),
    pytest.param(
        "cargo add -- alpha@1.0.0\ncargo add alpha@1.0.0 -- --version 1.0.0\n",
        "cargo add -- alpha@1.0.0\ncargo add alpha@2.0.0 -- --version 1.0.0\n",
        id="tokens-after-terminator",
    ),
]


@pytest.mark.parametrize("body", _UNCHANGED_COMMANDS)
def test_unsafe_or_ambiguous_commands_are_unchanged(body: str) -> None:
    """A command the pass cannot classify confidently keeps every byte."""
    markdown = _fence(body)

    updated, changed = _rewrite(markdown)

    assert changed is False, f"the command must not be rewritten: {body!r}"
    assert updated == markdown, "the command must be byte-identical"


@pytest.mark.parametrize(("body", "expected"), _REWRITTEN_COMMANDS)
def test_recognized_shell_commands_are_rewritten(body: str, expected: str) -> None:
    """A recognized command changes only the eligible version span."""
    updated, changed = _rewrite(_fence(body))

    assert changed is True, f"the command must be rewritten: {body!r}"
    assert updated == _fence(expected), updated


def test_a_trailing_blank_line_survives_a_command_rewrite(
    snapshot: SnapshotAssertion,
) -> None:
    """The shared fence reconstruction keeps a blank line before the closer."""
    markdown = "```console\ncargo add alpha@1.0.0\n\n```\n"

    updated, changed = _rewrite(markdown)

    assert changed is True, "the command must be rewritten"
    assert updated == snapshot, "the rewritten fence drifted from its snapshot"
    assert updated.endswith("\n\n```\n"), "the blank line before the closer is gone"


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
