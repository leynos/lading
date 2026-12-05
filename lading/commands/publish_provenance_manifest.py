r"""Cargo manifest adapter for the release-version port.

Reading and parsing the workspace manifest is infrastructure, so it lives here
rather than in the provenance policy: the policy receives a version value and
decides what it means, and this module turns a ``Cargo.toml`` into one.

The root manifest is the only manifest read. A workspace declared with
``[workspace.package].version`` carries one release version for its members; a
single-package repository declares ``[package].version`` instead. A member that
overrides its own version is reported by the advisory crate-version check
rather than rejected here.

Examples
--------
>>> from pathlib import Path
>>> from tempfile import TemporaryDirectory
>>> with TemporaryDirectory() as directory:
...     _ = Path(directory, "Cargo.toml").write_text(
...         '[workspace.package]\nversion = "0.10.0"\n', encoding="utf-8"
...     )
...     CargoManifestVersionSource(Path(directory)).declared_version()
'0.10.0'
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError

from lading.commands.publish_errors import PublishProvenanceError

MANIFEST_FILENAME = "Cargo.toml"
_WORKSPACE_PACKAGE_PATH: typ.Final[tuple[str, ...]] = ("workspace", "package")
_PACKAGE_PATH: typ.Final[tuple[str, ...]] = ("package",)


@dc.dataclass(frozen=True, slots=True)
class CargoManifestVersionSource:
    """Release-version source backed by the workspace root ``Cargo.toml``."""

    workspace_root: Path

    def declared_version(self) -> str:
        """Return the release version the root manifest declares.

        Returns
        -------
        str
            The declared version, unvalidated.

        Raises
        ------
        PublishProvenanceError
            If the manifest cannot be read or parsed, declares no version, or
            declares a non-string version.
        """
        manifest_path = self.workspace_root / MANIFEST_FILENAME
        document = _parse_manifest(manifest_path)
        version = _declared_version(document)
        if version is None:
            message = (
                f"The workspace manifest {manifest_path} declares neither "
                "[workspace.package].version nor [package].version, so the "
                "release version cannot be determined."
            )
            raise PublishProvenanceError(message)
        return version


def _declared_version(document: cabc.Mapping[str, object]) -> str | None:
    """Return the version declared for a release, preferring the workspace one."""
    for path in (_WORKSPACE_PACKAGE_PATH, _PACKAGE_PATH):
        table = _table_at(document, path)
        if table is None:
            continue
        declared = table.get("version")
        if declared is None:
            continue
        if not isinstance(declared, str):
            joined = ".".join(path)
            message = (
                f"The workspace manifest declares [{joined}].version as "
                f"{type(declared).__name__}; a semantic version string is "
                "required."
            )
            raise PublishProvenanceError(message)
        return declared
    return None


def _table_at(
    document: cabc.Mapping[str, object], path: cabc.Sequence[str]
) -> cabc.Mapping[str, object] | None:
    """Return the nested table at ``path``, or ``None`` when it is absent."""
    current: object = document
    for key in path:
        if not isinstance(current, cabc.Mapping):
            return None
        current = current.get(key)
    if not isinstance(current, cabc.Mapping):
        return None
    return typ.cast("cabc.Mapping[str, object]", current)


def _parse_manifest(manifest_path: Path) -> cabc.Mapping[str, object]:
    """Return the parsed ``Cargo.toml`` at ``manifest_path``."""
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        message = f"Failed to read the workspace manifest {manifest_path}: {exc}"
        raise PublishProvenanceError(message) from exc
    try:
        # ``tomlkit`` is used rather than ``tomllib`` for consistency with the
        # rest of the workspace manifests this project reads.
        return typ.cast("cabc.Mapping[str, object]", tomlkit.parse(text))
    except TOMLKitError as exc:
        message = f"Failed to parse the workspace manifest {manifest_path}: {exc}"
        raise PublishProvenanceError(message) from exc


__all__ = ["MANIFEST_FILENAME", "CargoManifestVersionSource"]
