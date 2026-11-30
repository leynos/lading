"""Documentation glob and exclusion fixtures for the bump BDD scenarios."""

from pathlib import Path

from pytest_bdd import given, parsers
from tomlkit import array, table

from lading import config as config_module
from lading.testing import toml_utils


def _append_documentation_pattern(
    workspace_directory: Path,
    field_name: str,
    pattern: str,
) -> None:
    """Append ``pattern`` to ``bump.documentation.<field_name>``."""
    config_path = workspace_directory / config_module.CONFIG_FILENAME
    document = toml_utils.load_or_create_document(config_path)
    bump_table = document.get("bump")
    if bump_table is None:
        bump_table = table()
        document["bump"] = bump_table
    documentation_table = bump_table.get("documentation")
    if documentation_table is None:
        documentation_table = table()
        bump_table["documentation"] = documentation_table
    field_value = documentation_table.get(field_name)
    if field_value is None:
        field_array = array()
        documentation_table[field_name] = field_array
    elif hasattr(field_value, "append"):
        field_array = field_value
    else:  # pragma: no cover - defensive guard for unexpected config edits
        message = f"bump.documentation.{field_name} must be an array"
        raise AssertionError(message)
    field_array.append(pattern)
    config_path.write_text(document.as_string(), encoding="utf-8")


@given(parsers.parse('bump.documentation.globs contains "{pattern}"'))
def given_documentation_glob(workspace_directory: Path, pattern: str) -> None:
    """Append ``pattern`` to the documentation glob list in ``lading.toml``.

    Parameters
    ----------
    workspace_directory : Path
        The workspace root containing ``lading.toml``.
    pattern : str
        The glob pattern to append to ``bump.documentation.globs``.

    Examples
    --------
    >>> import pathlib, tempfile
    >>> ws = pathlib.Path(tempfile.mkdtemp())
    >>> given_documentation_glob(ws, "docs/*.md")
    >>> "docs/*.md" in (ws / "lading.toml").read_text()
    True
    """
    _append_documentation_pattern(workspace_directory, "globs", pattern)


@given(parsers.parse('bump.documentation.exclude contains "{pattern}"'))
def given_documentation_exclude(workspace_directory: Path, pattern: str) -> None:
    """Append ``pattern`` to the documentation exclusion list in ``lading.toml``.

    Parameters
    ----------
    workspace_directory : Path
        The workspace root containing ``lading.toml``.
    pattern : str
        The glob pattern to append to ``bump.documentation.exclude``.

    Examples
    --------
    >>> import pathlib, tempfile
    >>> ws = pathlib.Path(tempfile.mkdtemp())
    >>> given_documentation_exclude(ws, "docs/*-migration-guide.md")
    >>> "docs/*-migration-guide.md" in (ws / "lading.toml").read_text()
    True
    """
    _append_documentation_pattern(workspace_directory, "exclude", pattern)
