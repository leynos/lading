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
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_includes import scan_includes
from lading.commands.bump_cargo_config_probe import (
    CargoConfigCandidates,
    ConfigSource,
    SelectedConfig,
    cargo_config_candidates,
    cargo_home,
    config_file,
    load_source,
)
from lading.commands.bump_cargo_config_probe import (
    examine_or_none as examine_or_none,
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
    "load_config",
    "select_config",
    "source_paths",
]

#: Bound on the include depth; Cargo configuration is shallow and small, so it
#: stops a pathological chain before it exhausts the recursion limit. The
#: per-entry bound lives with the grammar in ``bump_cargo_config_includes``.
_MAX_INCLUDE_DEPTH: typ.Final[int] = 32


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
        _collect_into(
            path, role, None, _Traversal(ordered, absent, set(), [0], frozenset())
        )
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
    _ordered, includes, missing = scan_includes(document, path, traversal.budget)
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
    if canonical in traversal.seen:
        return "repeated within its layer"
    return None


@dc.dataclass(slots=True)
class _Traversal:
    """Mutable accumulators shared across one layer's include traversal.

    ``budget`` is a one-element list holding the declarations charged so far;
    it is shared by every descendant so absent optional includes still consume
    the cumulative bound a ``seen``-only check would let escape.
    """

    ordered: list[ConfigSource]
    absent: list[Path]
    seen: set[Path]
    budget: list[int]
    ancestors: frozenset[Path] = frozenset()

    def descend(self, canonical: Path) -> _Traversal:
        """Return a traversal that shares accumulators but extends the path.

        Returns
        -------
        _Traversal
            A view whose ancestor set includes ``canonical`` and which shares
            ``ordered``, ``absent``, ``seen`` and ``budget`` with this one.
        """
        return _Traversal(
            ordered=self.ordered,
            absent=self.absent,
            seen=self.seen,
            budget=self.budget,
            ancestors=self.ancestors | {canonical},
        )
