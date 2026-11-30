r"""Release version and tag resolution for the publish provenance check.

The provenance check publishes nothing itself; it proves that the version
about to be published can be identified publicly. This module owns the first
half of that proof: reading the release version from the workspace root
manifest and rendering the tag that should carry it.

The root manifest is the only manifest read here. A workspace declared with
``[workspace.package].version`` carries one release version for its members;
a single-package repository declares ``[package].version`` instead. A member
that overrides its own version is reported by the crate-version check in
:mod:`lading.commands.publish_provenance` rather than rejected here.

Examples
--------
>>> from pathlib import Path
>>> from tempfile import TemporaryDirectory
>>> with TemporaryDirectory() as directory:
...     _ = Path(directory, "Cargo.toml").write_text(
...         '[workspace.package]\nversion = "0.10.0"\n', encoding="utf-8"
...     )
...     read_release_version(Path(directory))
'0.10.0'
>>> render_release_tag("v{version}", "0.10.0")
'v0.10.0'
>>> render_release_tag("release/{version}", "1.0.0-rc.1")
'release/1.0.0-rc.1'
"""

import collections.abc as cabc
import re
import typing as typ
from pathlib import Path

import tomlkit
from tomlkit.exceptions import TOMLKitError

from lading.commands.publish_errors import PublishProvenanceError

MANIFEST_FILENAME = "Cargo.toml"
VERSION_PLACEHOLDER = "{version}"
_WORKSPACE_PACKAGE_PATH: typ.Final[tuple[str, ...]] = ("workspace", "package")
_PACKAGE_PATH: typ.Final[tuple[str, ...]] = ("package",)

# SemVer 2.0.0, strictly. The CLI's ``VERSION_PATTERN`` accepts a wider
# grammar so an operator can pass a version lading itself does not manage, but
# a release identity must be exact: leading zeroes and empty identifiers name
# no published version, and a tag rendered from one would never match.
_SEMVER_PATTERN: typ.Final[re.Pattern[str]] = re.compile(
    r"^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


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


def read_release_version(workspace_root: Path) -> str:
    r"""Return the semantic release version declared by ``workspace_root``.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the Cargo workspace whose ``Cargo.toml`` is read.

    Returns
    -------
    str
        The version declared by ``[workspace.package].version`` when present,
        otherwise by ``[package].version``.

    Raises
    ------
    PublishProvenanceError
        If the manifest cannot be read or parsed, declares no version, declares
        a non-string version, or declares a version that is not a semantic
        version.

    Examples
    --------
    >>> from pathlib import Path
    >>> from tempfile import TemporaryDirectory
    >>> with TemporaryDirectory() as directory:
    ...     _ = Path(directory, "Cargo.toml").write_text(
    ...         '[package]\nversion = "1.2.3"\n', encoding="utf-8"
    ...     )
    ...     read_release_version(Path(directory))
    '1.2.3'
    """
    manifest_path = workspace_root / MANIFEST_FILENAME
    document = _parse_manifest(manifest_path)
    version = _declared_version(document)
    if version is None:
        message = (
            f"The workspace manifest {manifest_path} declares neither "
            "[workspace.package].version nor [package].version, so the release "
            "version cannot be determined."
        )
        raise PublishProvenanceError(message)
    if not _SEMVER_PATTERN.fullmatch(version):
        message = (
            f"The workspace manifest {manifest_path} declares version "
            f"{version!r}, which is not a semantic version in the form "
            "<major>.<minor>.<patch> with optional pre-release and build "
            "segments."
        )
        raise PublishProvenanceError(message)
    return version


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


def render_release_tag(tag_pattern: str, version: str) -> str:
    """Return the release tag ``tag_pattern`` renders for ``version``.

    Parameters
    ----------
    tag_pattern : str
        Template containing exactly one ``{version}`` placeholder, as validated
        by :class:`lading.config_publish_preflight.ProvenanceConfig`.
    version : str
        Semantic release version substituted into the placeholder.

    Returns
    -------
    str
        The tag expected to carry ``version``.

    Raises
    ------
    PublishProvenanceError
        If ``tag_pattern`` does not contain the ``{version}`` placeholder
        exactly once. The configuration layer rejects that pattern, so this
        guard protects callers that construct the value directly.

    Examples
    --------
    >>> render_release_tag("v{version}", "0.10.0")
    'v0.10.0'
    >>> render_release_tag("release/{version}", "1.0.0-rc.1")
    'release/1.0.0-rc.1'
    """
    if tag_pattern.count(VERSION_PLACEHOLDER) != 1:
        message = (
            f"Tag pattern {tag_pattern!r} must contain the "
            f"{VERSION_PLACEHOLDER} placeholder exactly once."
        )
        raise PublishProvenanceError(message)
    return tag_pattern.replace(VERSION_PLACEHOLDER, version)


__all__ = [
    "MANIFEST_FILENAME",
    "VERSION_PLACEHOLDER",
    "read_release_version",
    "render_release_tag",
]
