"""Traverse Cargo's ``include`` graph over the files it would read.

Cargo merges configuration from every ancestor, the ambient ``CARGO_HOME``, and
the top-level ``include`` key of each file it selects. This module owns the
include grammar and traversal; directory probing and single-file reading live in
:mod:`lading.commands.bump_cargo_config_probe`. The traversal never launches
``cargo config get``.

Examples
--------
>>> from pathlib import Path
>>> select_config(cargo_config_candidates(Path("/workspace"), {}), include_home=False)
SelectedConfig(sources=(), absent_optionals=())
"""

import collections.abc as cabc
import dataclasses as dc
import os
import stat
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_probe import (
    CargoConfigCandidates,
    ConfigSource,
    SelectedConfig,
    cargo_config_candidates,
    cargo_home,
    config_file,
    examine_or_none,
    load_source,
)
from lading.commands.bump_cargo_config_probe import (
    source_paths as source_paths,
)
from lading.utils.confinement import BumpPreflightError

__all__ = [
    "CargoConfigCandidates",
    "ConfigSource",
    "SelectedConfig",
    "cargo_config_candidates",
    "cargo_home",
    "config_file",
    "examine_or_none",
    "included_path",
    "load_config",
    "select_config",
    "source_paths",
]

_INCLUDE_KEY = "include"
_TOML_SUFFIX = ".toml"

#: Bounds on the include graph; Cargo configuration is shallow and small, so
#: they stop a pathological chain before it exhausts the recursion limit.
_MAX_INCLUDE_DEPTH: typ.Final[int] = 32
_MAX_INCLUDE_SOURCES: typ.Final[int] = 256


def load_config(config_path: Path) -> cabc.Mapping[str, typ.Any]:
    """Return the parsed configuration file, reporting read failures.

    Parameters
    ----------
    config_path : Path
        Configuration file to read.

    Returns
    -------
    cabc.Mapping[str, typ.Any]
        The parsed TOML document.

    Raises
    ------
    BumpPreflightError
        If the file cannot be read, decoded, or parsed as TOML.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by the probe helper
    document, _digest = load_source(config_path)
    return document


def select_config(
    candidates: CargoConfigCandidates,
    *,
    include_home: bool,
) -> SelectedConfig:
    """Return every configuration file Cargo would read for ``candidates``.

    Files are returned lowest precedence first: the Cargo home (when included),
    then the outermost ancestor down to the workspace root. An included file
    appears before the file that includes it, so a caller that keeps the last
    assignment observes the effective value. The Unix system directory is
    excluded here; the trust preflight refuses it through its own probe.

    Parameters
    ----------
    candidates : CargoConfigCandidates
        The probed directories.
    include_home : bool
        Whether to probe the ambient Cargo home. The confined bump path replaces
        that home with a private one, so it passes ``False``.

    Returns
    -------
    SelectedConfig
        The selected files, their digests, and their provenance.

    Raises
    ------
    BumpPreflightError
        If a selected file or an included file cannot be read, a directive is
        malformed, an include repeats within one layer, or includes form a
        cycle.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    ordered: list[ConfigSource] = []
    absent: list[Path] = []
    for directory, role in _probe_directories(candidates, include_home=include_home):
        path = config_file(directory)
        if path is None:
            continue
        # Cargo loads each probed file with its own visited set, so a diamond
        # inside one file is an error while the same file reached from two
        # layers is not.
        _collect_into(path, role, None, _Traversal(ordered, absent, set(), frozenset()))
    return SelectedConfig(sources=tuple(ordered), absent_optionals=tuple(absent))


def _probe_directories(
    candidates: CargoConfigCandidates,
    *,
    include_home: bool,
) -> cabc.Iterator[tuple[Path, str]]:
    """Yield each probed ``.cargo`` directory and its provenance role.

    Yields from lowest to highest precedence: the Cargo home (when included),
    then the outermost ancestor down to the workspace root. Cargo ranks the home
    directory lowest and the deepest file highest, so a caller that keeps the
    last assignment observes the effective value.

    Yields
    ------
    tuple[Path, str]
        A probed ``.cargo`` directory and its provenance role.
    """
    if include_home:
        yield candidates.home, "cargo-home"
    for directory in reversed(candidates.workspace):
        role = "workspace" if directory == candidates.workspace[0] else "ancestor"
        yield directory / ".cargo", role


def _collect_into(
    path: Path,
    role: str,
    included_from: Path | None,
    traversal: _Traversal,
) -> None:
    """Append ``path`` and its includes to the traversal, rejecting problems.

    Raises
    ------
    BumpPreflightError
        If an include repeats within this layer, a cycle is found, the graph
        exceeds its depth or total-source bound, or a file cannot be read.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    canonical = _admit_into_traversal(path, traversal)
    document, digest = load_source(path)
    _ordered, includes, missing = _scan_includes(document, path)
    traversal.absent.extend(missing)
    nested = traversal.descend(canonical)
    for target in includes:
        _collect_into(target, "include", path, nested)
    traversal.ordered.append(ConfigSource(path, role, included_from, digest, document))


def _admit_into_traversal(path: Path, traversal: _Traversal) -> Path:
    """Admit ``path``, rejecting a cycle, repeat, or oversize; return its path."""
    if len(traversal.ancestors) >= _MAX_INCLUDE_DEPTH:
        message = (
            f"Cargo configuration include chain at {path} is deeper than "
            f"{_MAX_INCLUDE_DEPTH} levels"
        )
        raise BumpPreflightError(message)
    canonical = path.resolve(strict=False)
    reason = _unvisited_reason(canonical, traversal)
    if reason is not None:
        message = f"Cargo configuration include {reason}: {path}"
        raise BumpPreflightError(message)
    traversal.seen.add(canonical)
    return canonical


def _unvisited_reason(canonical: Path, traversal: _Traversal) -> str | None:
    """Return why ``canonical`` may not be revisited, or :data:`None` if it may.

    Cargo's include loader inserts into one visited set per layer and fails on a
    repeat, so a duplicate or diamond is an error, not a skip.

    Returns
    -------
    str | None
        The rejection reason, or :data:`None` when it may be admitted.
    """
    if canonical in traversal.ancestors:
        return "include cycle"
    if len(traversal.seen) >= _MAX_INCLUDE_SOURCES:
        return "graph over the source bound"
    if canonical in traversal.seen:
        return "repeated within its layer"
    return None


@dc.dataclass(slots=True)
class _Traversal:
    """Mutable accumulator and visited set for one layer's include traversal."""

    ordered: list[ConfigSource]
    absent: list[Path]
    seen: set[Path]
    ancestors: frozenset[Path] = frozenset()

    def descend(self, canonical: Path) -> _Traversal:
        """Return a traversal that shares accumulators but extends the path.

        Returns
        -------
        _Traversal
            A view whose ancestor set includes ``canonical``.
        """
        return _Traversal(
            ordered=self.ordered,
            absent=self.absent,
            seen=self.seen,
            ancestors=self.ancestors | {canonical},
        )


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
    ordered, _existing, _absent = _scan_includes(document, config_path)
    return ordered


def _scan_includes(
    document: cabc.Mapping[str, typ.Any],
    config_path: Path,
) -> tuple[tuple[Path, ...], tuple[Path, ...], tuple[Path, ...]]:
    """Resolve every include once: all targets, the existing, the absent.

    Returns
    -------
    tuple[tuple[Path, ...], tuple[Path, ...], tuple[Path, ...]]
        Targets in declaration order, those to traverse, and absent optionals.

    Raises
    ------
    BumpPreflightError
        If a directive is malformed, a file exceeds the source bound, or a
        target exists as a non-regular file.
    """
    ordered: list[Path] = []
    existing: list[Path] = []
    absent: list[Path] = []
    entries = _include_value(document, config_path)
    # Absent optional includes are probed but never enter ``traversal.seen``,
    # so they would escape the total-source bound. Charging every declared
    # entry here, before probing, closes that gap.
    if len(entries) > _MAX_INCLUDE_SOURCES:
        message = (
            f"{config_path} declares {len(entries)} include entries, more than "
            f"the {_MAX_INCLUDE_SOURCES}-source bound"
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
