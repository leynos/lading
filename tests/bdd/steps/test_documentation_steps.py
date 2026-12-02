"""Behavioural steps for dependency tables inside documentation fences.

These steps cover the locations `lading bump` rewrites in a Markdown TOML
fence, as opposed to the fence-rendering mechanics. They live together so the
fixture content and the assertions that read it stay in one place.
"""

import dataclasses as dc
import textwrap
import typing as typ
from pathlib import Path

from pytest_bdd import given, parsers, then


@dc.dataclass(frozen=True, slots=True)
class DocumentationFenceFixture:
    """The documentation fence a scenario wrote and the bytes it left.

    Attributes
    ----------
    crate_name : str
        The crate whose dependency entries the fences declare.
    original_bytes : bytes
        The file's bytes read back immediately after writing, so a later
        comparison is against what was actually written rather than against a
        re-encoding that would assume the platform's newline handling.
    """

    crate_name: str
    original_bytes: bytes


def _dependency_fences(crate_name: str, version: str) -> str:
    """Return a README whose fences show a workspace and a target dependency."""
    return textwrap.dedent(
        f"""
        # Usage

        ```toml
        [workspace.dependencies]
        {crate_name} = "{version}"
        ```

        ```toml
        [target.'cfg(unix)'.dependencies]
        {crate_name} = "{version}"
        ```
        """
    ).lstrip()


def workspace_file_content(docstring: str) -> str:
    """Return the exact file text represented by a Gherkin docstring."""
    return docstring.rstrip("\n") + "\n"


@given(
    parsers.parse('the workspace file "{relative_path}" contains:'),
)
def given_workspace_file(
    workspace_directory: Path,
    relative_path: str,
    docstring: str,
) -> None:
    """Write ``docstring`` to ``relative_path`` beneath the workspace root."""
    path = workspace_directory / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(workspace_file_content(docstring), encoding="utf-8", newline="\n")


@given(
    parsers.parse(
        "the workspace README contains workspace and target dependency snippets"
        ' for "{crate_name}"'
    ),
    target_fixture="documentation_fence",
)
def given_workspace_readme_workspace_and_target_snippets(
    workspace_directory: Path, crate_name: str
) -> DocumentationFenceFixture:
    """Write a README whose fences show a workspace and a target dependency."""
    readme_path = workspace_directory / "README.md"
    readme_path.write_text(_dependency_fences(crate_name, "0.1.0"), encoding="utf-8")
    return DocumentationFenceFixture(
        crate_name=crate_name, original_bytes=readme_path.read_bytes()
    )


@then(
    parsers.parse(
        'the workspace and target documentation fences record version "{version}"'
    )
)
def then_fences_record_version(
    cli_run: dict[str, typ.Any],
    documentation_fence: DocumentationFenceFixture,
    version: str,
) -> None:
    """Assert each documented dependency location carries ``version``."""
    contents = (cli_run["workspace"] / "README.md").read_text(encoding="utf-8")
    assert contents == _dependency_fences(documentation_fence.crate_name, version), (
        f"expected both fences rewritten to version {version!r}: {contents!r}"
    )


@then("the workspace and target documentation file is unchanged")
def then_documentation_file_unchanged(
    cli_run: dict[str, typ.Any],
    documentation_fence: DocumentationFenceFixture,
) -> None:
    """Assert the documentation file is byte-for-byte what the scenario wrote.

    The comparison reads bytes rather than text: ``read_text`` normalizes line
    endings, which would hide a rewrite that changed them.
    """
    contents = (cli_run["workspace"] / "README.md").read_bytes()
    assert contents == documentation_fence.original_bytes, (
        f"a dry run must not modify the documentation file: {contents!r}"
    )
