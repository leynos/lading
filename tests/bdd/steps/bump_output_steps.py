"""BDD steps for the bump report lines and documentation-file assertions."""

import re
import typing as typ

from pytest_bdd import parsers, then

from .bump_documentation_fixtures import mixed_fence_body

_LISTED_PATH_LABELS = {
    "manifest": "updated manifest",
    "documentation": "changed documentation file",
    "README": "transposed README",
    "lockfile": "refreshed lockfile",
}


@then(
    parsers.re(
        r"the CLI output lists (?P<kind>manifest|documentation|README|lockfile) path"
        r' "(?P<expected>[^"]+)"'
    )
)
def then_cli_output_lists_path(
    cli_run: dict[str, typ.Any], kind: str, expected: str
) -> None:
    """Assert that the CLI output includes ``expected`` as a ``kind`` path line."""
    assert cli_run["returncode"] == 0, (
        f"listing a {kind} path requires a successful bump run; "
        f"stderr:\n{cli_run['stderr']}"
    )
    stdout_lines = [line.strip() for line in cli_run["stdout"].splitlines()]
    assert expected in stdout_lines, (
        f"the output must acknowledge the {_LISTED_PATH_LABELS[kind]} {expected!r}"
    )


@then(
    parsers.re(
        r"the CLI output lists (?P<kind>manifest|documentation|README|lockfile) path"
        r' "(?P<expected>[^"]+)" once'
    )
)
def then_cli_output_lists_path_once(
    cli_run: dict[str, typ.Any], kind: str, expected: str
) -> None:
    """Assert ``expected`` appears exactly once as a ``kind`` path line."""
    assert cli_run["returncode"] == 0, (
        f"listing a {kind} path requires a successful bump run; "
        f"stderr:\n{cli_run['stderr']}"
    )
    stdout_lines = [line.strip() for line in cli_run["stdout"].splitlines()]
    matches = [line for line in stdout_lines if line == expected]
    assert len(matches) == 1, (
        f"the output must acknowledge the {_LISTED_PATH_LABELS[kind]} "
        f"{expected!r} exactly once; got {len(matches)} of {stdout_lines!r}"
    )


_TOML_FENCE = re.compile(r"^```toml\n(?P<body>.*?)^```$", re.DOTALL | re.MULTILINE)


def _documentation_text(cli_run: dict[str, typ.Any], relative_path: str) -> str:
    """Return the documentation file's complete text."""
    return (cli_run["workspace"] / relative_path).read_text(encoding="utf-8")


def _documentation_bytes(cli_run: dict[str, typ.Any], relative_path: str) -> str:
    """Return the file decoded without newline translation."""
    return (cli_run["workspace"] / relative_path).read_bytes().decode("utf-8")


def _assert_documentation_fragment(
    cli_run: dict[str, typ.Any],
    relative_path: str,
    fragment: str,
    *,
    should_contain: bool,
) -> None:
    """Assert the documentation file contains or omits ``fragment``."""
    normalized = fragment.replace(r"\"", '"')
    contents = _documentation_text(cli_run, relative_path)
    if should_contain:
        assert normalized in contents, (
            f"the documentation file {relative_path!r} must contain {fragment!r} "
            "after the bump"
        )
    else:
        assert normalized not in contents, (
            f"the documentation file {relative_path!r} must not contain "
            f"{fragment!r} after the bump; got:\n{contents}"
        )


@then(parsers.parse('the documentation file "{relative_path}" contains "{expected}"'))
def then_documentation_contains(
    cli_run: dict[str, typ.Any], relative_path: str, expected: str
) -> None:
    """Assert that ``expected`` appears in the specified documentation file."""
    _assert_documentation_fragment(
        cli_run, relative_path, expected, should_contain=True
    )


@then(
    parsers.parse(
        'the documentation file "{relative_path}" does not contain "{unexpected}"'
    )
)
def then_documentation_does_not_contain(
    cli_run: dict[str, typ.Any], relative_path: str, unexpected: str
) -> None:
    """Assert that ``unexpected`` is absent from the documentation file."""
    _assert_documentation_fragment(
        cli_run, relative_path, unexpected, should_contain=False
    )


@then(
    parsers.parse(
        'the documentation file "{relative_path}" retains the fence "{fence_name}"'
    )
)
def then_documentation_retains_fence(
    cli_run: dict[str, typ.Any], relative_path: str, fence_name: str
) -> None:
    """Assert the named source fence survives as one identical fence body."""
    expected = mixed_fence_body(fence_name)
    contents = _documentation_bytes(cli_run, relative_path)
    bodies = [match.group("body") for match in _TOML_FENCE.finditer(contents)]
    assert bodies.count(expected) == 1, (
        f"the {fence_name!r} fence must survive the bump as exactly one "
        f"complete and identical fence in {relative_path!r}; "
        f"expected body:\n{expected!r}\ngot bodies:\n{bodies!r}"
    )


@then(parsers.parse('the crate "{crate_name}" README contains "{expected}"'))
def then_crate_readme_contains(
    cli_run: dict[str, typ.Any], crate_name: str, expected: str
) -> None:
    """Assert that the adopted crate README contains ``expected``."""
    readme_path = cli_run["workspace"] / "crates" / crate_name / "README.md"
    normalized_expected = expected.replace(r"\"", '"')
    contents = readme_path.read_text(encoding="utf-8")
    assert normalized_expected in contents, (
        f"the {crate_name!r} crate README must contain {expected!r} after the bump"
    )


def _assert_cli_output_fragment(
    cli_run: dict[str, typ.Any], fragment: str, *, should_contain: bool
) -> None:
    """Assert that the bump output contains or omits ``fragment``."""
    assert cli_run["returncode"] == 0, (
        f"the output assertion requires a successful bump run; "
        f"stderr:\n{cli_run['stderr']}"
    )
    stdout = cli_run["stdout"]
    if should_contain:
        assert fragment in stdout, (
            f"the output must contain {fragment!r}; got:\n{stdout}"
        )
    else:
        assert fragment not in stdout, (
            f"the output must not contain {fragment!r}; got:\n{stdout}"
        )


@then(parsers.parse('the CLI output contains "{expected}"'))
def then_cli_output_contains(cli_run: dict[str, typ.Any], expected: str) -> None:
    """Assert that the bump output contains ``expected``."""
    _assert_cli_output_fragment(cli_run, expected, should_contain=True)


@then(parsers.parse('the CLI output does not contain "{unexpected}"'))
def then_cli_output_does_not_contain(
    cli_run: dict[str, typ.Any], unexpected: str
) -> None:
    """Assert that the bump output omits ``unexpected``."""
    _assert_cli_output_fragment(cli_run, unexpected, should_contain=False)
