"""Fixtures for the Cargo command-rewriting documentation scenario.

The configuration fixtures module is at its line limit, so the two steps that
only this scenario needs live here.
"""

import typing as typ
from pathlib import Path

from pytest_bdd import given, parsers
from tomlkit import array, table
from tomlkit.items import Array as ArrayItem
from tomlkit.items import Table as TableItem

from lading import config as config_module
from lading.testing import toml_utils

if typ.TYPE_CHECKING:
    from tomlkit.toml_document import TOMLDocument

__all__ = [
    "given_documentation_command_language",
    "given_workspace_readme_command",
]


def _documentation_table(
    workspace_directory: Path,
) -> tuple[Path, TOMLDocument, TableItem]:
    """Return the config path, document, and ``bump.documentation`` table.

    Parameters
    ----------
    workspace_directory : Path
        The workspace root containing ``lading.toml``.

    Returns
    -------
    tuple[Path, TOMLDocument, TableItem]
        The configuration path, the parsed document, and the documentation
        table, which is created when absent.

    Raises
    ------
    TypeError
        If an existing ``bump`` or ``documentation`` value is not a table.
    """
    config_path = workspace_directory / config_module.CONFIG_FILENAME
    document = toml_utils.load_or_create_document(config_path)
    bump_table = toml_utils.ensure_table(document, "bump")
    documentation = bump_table.get("documentation")
    if documentation is None:
        documentation = table()
        bump_table["documentation"] = documentation
    if not isinstance(documentation, TableItem):
        message = "bump.documentation must be a table"
        raise TypeError(message)
    return config_path, document, documentation


@given(parsers.parse('bump.documentation.command_languages contains "{language}"'))
def given_documentation_command_language(
    workspace_directory: Path, language: str
) -> None:
    """Append ``language`` to ``bump.documentation.command_languages``.

    Parameters
    ----------
    workspace_directory : Path
        The workspace root containing ``lading.toml``.
    language : str
        The fence language to add.

    Raises
    ------
    TypeError
        If the existing ``command_languages`` value is not an array.

    Examples
    --------
    >>> import pathlib, tempfile
    >>> ws = pathlib.Path(tempfile.mkdtemp())
    >>> given_documentation_command_language(ws, "console")
    >>> "command_languages" in (ws / "lading.toml").read_text()
    True
    """
    config_path, document, documentation = _documentation_table(workspace_directory)
    languages = documentation.get("command_languages")
    if languages is None:
        languages = array()
        documentation["command_languages"] = languages
    if not isinstance(languages, ArrayItem):
        message = "bump.documentation.command_languages must be an array"
        raise TypeError(message)
    languages.append(language)
    config_path.write_text(document.as_string(), encoding="utf-8")


@given(
    parsers.parse(
        'the workspace README contains a console Cargo command for "{crate_name}"'
    )
)
def given_workspace_readme_command(workspace_directory: Path, crate_name: str) -> None:
    """Write a README whose console fence installs ``crate_name``.

    Parameters
    ----------
    workspace_directory : Path
        The workspace root that receives ``README.md``.
    crate_name : str
        The crate named by the documented command.
    """
    (workspace_directory / "README.md").write_text(
        f"# Usage\n\n```console\n$ cargo add {crate_name}@0.1.0\n```\n",
        encoding="utf-8",
        newline="\n",
    )
