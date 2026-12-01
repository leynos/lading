"""Property tests for the Cargo command documentation rewriter.

The invariants span generated command shapes: target selection, idempotence,
and exact composition for every safe version form. The named examples live in
:mod:`tests.unit.test_bump_commands`.
"""

import typing as typ

import hypothesis.strategies as st
from hypothesis import given, settings

from lading.commands import bump_commands

_TARGET = "alpha"
_OTHER = "beta"
_TARGET_VERSION = "2.0.0"
_SAFE_REWRITES: typ.Final[dict[str, str]] = {
    "1.0.0": "2.0.0",
    "^1.0.0": "^2.0.0",
    "~1.0.0": "~2.0.0",
    "=1.0.0": "=2.0.0",
    ">=1": ">=2.0.0",
}
_UNSAFE_VERSIONS: typ.Final[tuple[str, ...]] = (
    "latest",
    "*",
    "${VERSION:-1.0.0}",
)


def _fence(body: str) -> str:
    """Return ``body`` wrapped in a console fence."""
    return f"```console\n{body}\n```\n"


def _rewrite(markdown: str) -> tuple[str, bool]:
    """Rewrite ``markdown`` for the target crate and version."""
    return bump_commands.rewrite_markdown_command_fences(
        markdown, {_TARGET}, _TARGET_VERSION, ("console",)
    )


def _quote_if_redirection(text: str) -> str:
    """Quote text that the shell would otherwise read as redirection."""
    return f"'{text}'" if "<" in text or ">" in text else text


def _command(crate: str, version: str, *, attached: bool) -> str:
    """Return a generated Cargo command using one version form."""
    prefix = "$ cargo +nightly " if attached else "cargo "
    if attached:
        return f"{prefix}add {_quote_if_redirection(f'{crate}@{version}')}"
    option = "--vers" if len(version) % 2 == 0 else "--version"
    return f"{prefix}install {crate} {option} {_quote_if_redirection(version)}"


_SAFE_COMMANDS = st.builds(
    _command,
    st.just(_TARGET),
    st.sampled_from(tuple(_SAFE_REWRITES)),
    attached=st.booleans(),
)
_OTHER_COMMANDS = st.builds(
    _command,
    st.just(_OTHER),
    st.sampled_from((*_SAFE_REWRITES, *_UNSAFE_VERSIONS)),
    attached=st.booleans(),
)


@settings(max_examples=50)
@given(command=_SAFE_COMMANDS)
def test_safe_commands_rewrite_only_the_version(command: str) -> None:
    """A safe target command changes exactly the version substring."""
    markdown = _fence(command)

    updated, changed = _rewrite(markdown)

    version = next(old for old in _SAFE_REWRITES if old in command)
    expected = _fence(command.replace(version, _SAFE_REWRITES[version], 1))
    assert changed is True, f"the target command must be rewritten: {command!r}"
    assert updated == expected, f"only the version may change: {updated!r}"


@settings(max_examples=50)
@given(command=_SAFE_COMMANDS)
def test_rewriting_a_command_twice_is_idempotent(command: str) -> None:
    """A second pass over a rewritten command reports no change."""
    once, _changed = _rewrite(_fence(command))

    twice, changed_again = _rewrite(once)

    assert changed_again is False, "the already-current command must not change"
    assert twice == once, "a repeated rewrite must return identical text"


@settings(max_examples=50)
@given(command=_OTHER_COMMANDS)
def test_non_target_commands_are_never_rewritten(command: str) -> None:
    """A command naming only a non-target crate keeps every byte."""
    markdown = _fence(command)

    updated, changed = _rewrite(markdown)

    assert changed is False, f"a non-target command must not change: {command!r}"
    assert updated == markdown, "the non-target command must be byte-identical"


@settings(max_examples=50)
@given(
    command=st.builds(
        _command,
        st.just(_TARGET),
        st.sampled_from(_UNSAFE_VERSIONS),
        attached=st.booleans(),
    )
)
def test_unsafe_versions_are_never_rewritten(command: str) -> None:
    """A target command with an unsafe version value keeps every byte."""
    markdown = _fence(command)

    updated, changed = _rewrite(markdown)

    assert changed is False, f"an unsafe value must not change: {command!r}"
    assert updated == markdown, "the command must be byte-identical"
