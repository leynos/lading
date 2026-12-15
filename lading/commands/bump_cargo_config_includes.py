"""Parse and resolve the ``include`` grammar of Cargo configuration.

Cargo's top-level ``include`` key names further configuration files, which may
themselves include others. This module owns one file's declaration syntax: how
an entry becomes a path, which entries are required or optional, and how the
shared traversal budget is charged. Walking the resulting graph, and refusing a
cycle or a repeat, lives in
:mod:`lading.commands.bump_cargo_config_sources`.

Examples
--------
>>> from pathlib import Path
>>> included_path({"include": ["extra.toml"]}, Path("/ws/.cargo/config.toml"))
(PosixPath('/ws/.cargo/extra.toml'),)
"""

import collections.abc as cabc
import os
import stat
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_probe import examine_or_none
from lading.utils.confinement import BumpPreflightError

__all__ = ["included_path", "scan_includes"]

_INCLUDE_KEY = "include"
_TOML_SUFFIX = ".toml"

#: Bound on declared include entries across one layer's traversal; Cargo
#: configuration is shallow and small, so it stops a pathological chain.
MAX_INCLUDE_SOURCES: typ.Final[int] = 256


def included_path(
    document: cabc.Mapping[str, typ.Any],
    config_path: Path,
) -> tuple[Path, ...]:
    """Return the include targets Cargo would load for one file, left to right.

    Parameters
    ----------
    document : cabc.Mapping[str, typ.Any]
        The parsed configuration document.
    config_path : Path
        The file that declares the includes, used to resolve relative paths.

    Returns
    -------
    tuple[Path, ...]
        The include targets in declaration order, including any absent required
        or optional ones. Callers distinguish absence with their own probe.

    Raises
    ------
    BumpPreflightError
        If a directive is malformed or an include path does not end in
        ``.toml``.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by the scan helper
    ordered, _existing, _absent = scan_includes(document, config_path, [0])
    return ordered


def scan_includes(
    document: cabc.Mapping[str, typ.Any],
    config_path: Path,
    budget: list[int],
) -> tuple[tuple[Path, ...], tuple[Path, ...], tuple[Path, ...]]:
    """Resolve every include once: all targets, the existing, the absent.

    ``budget`` is the traversal-wide one-element counter; every declared entry,
    present or absent, is charged to it before probing, so a file cannot declare
    more includes than the shared source bound allows.

    Parameters
    ----------
    document : cabc.Mapping[str, typ.Any]
        The parsed configuration document.
    config_path : Path
        The file that declares the includes.
    budget : list[int]
        A one-element counter shared across the whole include traversal.

    Returns
    -------
    tuple[tuple[Path, ...], tuple[Path, ...], tuple[Path, ...]]
        Targets in declaration order, those to traverse, and absent optionals.

    Raises
    ------
    BumpPreflightError
        If a directive is malformed, the shared source bound is exceeded, or a
        target exists as a non-regular file.
    """
    ordered: list[Path] = []
    existing: list[Path] = []
    absent: list[Path] = []
    entries = _include_value(document, config_path)
    # Absent optional includes are probed but never enter the traversal's
    # ``seen`` set, so they would escape a ``seen``-only bound. Charging every
    # declared entry to the shared counter, before probing, closes that gap.
    budget[0] += len(entries)
    if budget[0] > MAX_INCLUDE_SOURCES:
        message = (
            f"{config_path} declares includes beyond the shared "
            f"{MAX_INCLUDE_SOURCES}-source bound"
        )
        raise BumpPreflightError(message)
    for entry in entries:
        target, optional = _include_entry(entry, config_path)
        ordered.append(target)
        if _include_exists(target) or not optional:
            # A missing required include is kept so the read that follows
            # reports the standard failure.
            existing.append(target)
        else:
            absent.append(target)
    return tuple(ordered), tuple(existing), tuple(absent)


def _include_value(
    document: cabc.Mapping[str, typ.Any],
    config_path: Path,
) -> cabc.Sequence[object]:
    """Return the include array, or ``()``, rejecting a non-array directive.

    Returns
    -------
    cabc.Sequence[object]
        The declared entries, or an empty tuple when none is declared.

    Raises
    ------
    BumpPreflightError
        If ``include`` is a bare string or otherwise not an array.
    """
    value = document.get(_INCLUDE_KEY)
    if value is None:
        return ()
    if isinstance(value, str | bytes) or not isinstance(value, cabc.Sequence):
        message = f"{config_path}: include must be an array of paths or tables"
        raise BumpPreflightError(message)
    return value


def _include_entry(entry: object, config_path: Path) -> tuple[Path, bool]:
    """Return one include entry's resolved path and optional flag."""
    match entry:
        case str():
            return _include_path(entry, config_path), False
        case cabc.Mapping():
            return _include_table(
                typ.cast("cabc.Mapping[str, typ.Any]", entry), config_path
            )
        case _:
            message = f"{config_path}: include entries must be paths or tables"
            raise BumpPreflightError(message)


def _include_table(
    entry: cabc.Mapping[str, typ.Any],
    config_path: Path,
) -> tuple[Path, bool]:
    """Return a table-form include entry's path and optional flag."""
    path_value = entry.get("path")
    if not isinstance(path_value, str):
        message = f"{config_path}: include table must name a string path"
        raise BumpPreflightError(message)
    optional_value = entry.get("optional", False)
    if not isinstance(optional_value, bool):
        message = f"{config_path}: include optional must be a boolean"
        raise BumpPreflightError(message)
    return _include_path(path_value, config_path), optional_value


def _include_path(path_text: str, config_path: Path) -> Path:
    """Return the resolved path for one include target."""
    candidate = Path(path_text)
    # Cargo requires a real ``.toml`` extension, so a file literally named
    # ``.toml`` (suffix ``.toml`` but no stem) is rejected: ``Path.suffix``
    # alone would accept it, so the stem must be non-empty too.
    if candidate.suffix != _TOML_SUFFIX or not candidate.stem:
        message = f"{config_path}: included path must name a .toml file: {path_text}"
        raise BumpPreflightError(message)
    if not candidate.is_absolute():
        # Cargo resolves an include path against the file that includes it.
        candidate = config_path.parent / candidate
    # Cargo removes ``..`` components lexically before probing the path, so a
    # missing intermediate directory must not hide the file it resolves to.
    return Path(os.path.normpath(candidate))


def _include_exists(path: Path) -> bool:
    """Return whether an include target exists, rejecting a non-regular file."""
    status = examine_or_none(path)
    if status is None:
        return False
    if not stat.S_ISREG(status.st_mode):
        message = f"included Cargo configuration is not a regular file: {path}"
        raise BumpPreflightError(message)
    return True
