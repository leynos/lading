"""Select and traverse the Cargo configuration files a bump may load.

Cargo merges configuration from every ancestor of its working directory, the
ambient ``CARGO_HOME``, and the top-level ``include`` key of each file it
selects. The bump preflight must know exactly which files those are before the
first Cargo launch, so that the trust decision and the lockfile override check
inspect the same set. This module owns selection and include traversal only; it
holds no trust policy, so the bump preflight and the standalone lockfile helper
can share it while keeping their own decisions.

The traversal is scoped to ``lading bump``: it reads configuration files to
prove their identity, and it never launches ``cargo config get``. Files are
parsed with ``tomlkit`` because Cargo accepts TOML 1.1 syntax such as multiline
inline tables, which Python 3.14's ``tomllib`` rejects.

Examples
--------
>>> from pathlib import Path
>>> candidates = cargo_config_candidates(Path("/workspace"), {})
>>> candidates.workspace[0]
PosixPath('/workspace')
>>> candidates.system
PosixPath('/etc/cargo')
"""

import collections.abc as cabc
import dataclasses as dc
import os
import stat
import typing as typ
from pathlib import Path

from tomlkit import parse as parse_toml
from tomlkit.exceptions import TOMLKitError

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

_CONFIG_NAME = "config"
_CONFIG_TOML_NAME = "config.toml"
_INCLUDE_KEY = "include"
_TOML_SUFFIX = ".toml"


@dc.dataclass(frozen=True, slots=True)
class CargoConfigCandidates:
    """The directory locations Cargo probes for configuration.

    Attributes
    ----------
    workspace : tuple[Path, ...]
        The workspace root and every ancestor directory, nearest first, as
        Cargo walks them.
    home : Path
        The ``CARGO_HOME`` directory as Cargo resolves it.
    system : Path
        The Unix system configuration directory, ``/etc/cargo``. It is reported
        even on platforms Cargo does not probe there, so the caller can decide
        whether the location is enforceable.
    """

    workspace: tuple[Path, ...]
    home: Path
    system: Path


@dc.dataclass(frozen=True, slots=True)
class ConfigSource:
    """One configuration file Cargo would read and how it was selected.

    Attributes
    ----------
    path : Path
        The selected file, spelled as it is opened.
    role : str
        Provenance label: ``workspace`` for the canonical root, ``ancestor``
        for a directory above it, ``cargo-home`` for the ambient home, or
        ``include`` for a file pulled in by another file's ``include``.
    included_from : Path | None
        The file whose ``include`` entry selected this one, or :data:`None` for
        a probed file.
    """

    path: Path
    role: str
    included_from: Path | None = None


@dc.dataclass(frozen=True, slots=True)
class SelectedConfig:
    """An ordered, de-duplicated configuration selection with include edges.

    Attributes
    ----------
    sources : tuple[ConfigSource, ...]
        Every selected file, outermost layer first, matching Cargo's merge
        order. An included file appears before the file that includes it.
    absent_optionals : tuple[Path, ...]
        Optional include targets that did not exist when the selection was
        made. They are recorded so a later recheck can notice one becoming
        active.
    """

    sources: tuple[ConfigSource, ...]
    absent_optionals: tuple[Path, ...] = ()


def source_paths(sources: cabc.Iterable[ConfigSource]) -> tuple[Path, ...]:
    """Return each source's path, preserving order.

    Parameters
    ----------
    sources : cabc.Iterable[ConfigSource]
        Selected configuration sources.

    Returns
    -------
    tuple[Path, ...]
        The paths in the sources' own order.

    Examples
    --------
    >>> source_paths(())
    ()
    """
    return tuple(source.path for source in sources)


def cargo_home(workspace_root: Path, environ: cabc.Mapping[str, str]) -> Path:
    """Return the ``CARGO_HOME`` directory as Cargo resolves it.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root, Cargo's working directory for a bump.
    environ : cabc.Mapping[str, str]
        Environment used to resolve ``CARGO_HOME``.

    Returns
    -------
    Path
        ``CARGO_HOME`` when set, joined to the workspace root when relative,
        otherwise the invoking account's ``~/.cargo``.
    """
    configured = environ.get("CARGO_HOME")
    if not configured:
        return _account_cargo_home()
    home = Path(configured)
    if home.is_absolute():
        return home
    # Cargo joins a relative CARGO_HOME to its working directory and does not
    # expand ``~``, so neither does this.
    return workspace_root / home


def _account_cargo_home() -> Path:
    """Return the invoking account's default Cargo directory."""
    return Path.home() / ".cargo"


def cargo_config_candidates(
    workspace_root: Path,
    environ: cabc.Mapping[str, str],
) -> CargoConfigCandidates:
    """Return the directories Cargo probes for configuration.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root.
    environ : cabc.Mapping[str, str]
        Environment used to resolve ``CARGO_HOME``.

    Returns
    -------
    CargoConfigCandidates
        The workspace-and-ancestor chain, the Cargo home, and the Unix system
        directory.
    """
    workspace = (workspace_root, *workspace_root.parents)
    return CargoConfigCandidates(
        workspace=workspace,
        home=cargo_home(workspace_root, environ),
        system=Path("/etc/cargo"),
    )


def config_file(directory: Path) -> Path | None:
    """Return the path Cargo would read from ``directory``, or :data:`None`.

    Parameters
    ----------
    directory : Path
        A directory Cargo probes, conventionally named ``.cargo``.

    Returns
    -------
    Path | None
        The extensionless ``config`` when present, otherwise ``config.toml``,
        otherwise :data:`None`. The legacy spelling wins because Cargo prefers
        it and ignores the other file when both exist.

    Raises
    ------
    BumpPreflightError
        If a candidate exists but cannot be examined, or exists as a
        non-regular file.
    """
    regular: list[Path] = []
    for name in (_CONFIG_NAME, _CONFIG_TOML_NAME):
        status = examine_or_none(directory / name)
        if status is None:
            continue
        if not stat.S_ISREG(status.st_mode):
            message = f"Cargo configuration is not a regular file: {directory / name}"
            raise BumpPreflightError(message)
        regular.append(directory / name)
    if not regular:
        return None
    return regular[0]


def select_config(
    candidates: CargoConfigCandidates,
    *,
    include_home: bool,
) -> SelectedConfig:
    """Return every configuration file Cargo would read for ``candidates``.

    Files are returned lowest precedence first: the Cargo home (when included),
    then the outermost ancestor down to the workspace root. A later file
    overrides an earlier one, and an included file appears before the file that
    includes it, so a caller that keeps the last assignment observes the
    effective value. The Unix system directory is deliberately excluded here;
    the bump trust preflight refuses that location outright through its own
    probe.

    Parameters
    ----------
    candidates : CargoConfigCandidates
        The probed directories.
    include_home : bool
        Whether to probe the ambient Cargo home. The confined bump path replaces
        that home with a private one, so it passes ``False`` and the excluded
        directory is neither loaded nor copied.

    Returns
    -------
    SelectedConfig
        The selected files and their provenance.

    Raises
    ------
    BumpPreflightError
        If a selected file or an included file cannot be read, a directive is
        malformed, or includes form a cycle.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    ordered: list[ConfigSource] = []
    absent: list[Path] = []
    seen: set[Path] = set()
    for directory, role in _probe_directories(candidates, include_home=include_home):
        path = config_file(directory)
        if path is None:
            continue
        _collect_into(path, role, None, _Selection(ordered, absent, seen))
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
    selection: _Selection,
) -> None:
    """Append ``path`` and its includes to the selection, rejecting cycles.

    Raises
    ------
    BumpPreflightError
        If an include cycle is found or a file cannot be read.
    """
    canonical = path.resolve(strict=False)
    if canonical in selection.ancestors:
        message = f"Cargo configuration include cycle at {path}"
        raise BumpPreflightError(message)
    if canonical in selection.seen:
        return
    selection.seen.add(canonical)
    document = load_config(path)
    includes, missing = _partition_includes(document, path)
    selection.absent.extend(missing)
    nested = selection.descend(canonical)
    for target in includes:
        _collect_into(target, "include", path, nested)
    selection.ordered.append(
        ConfigSource(path=path, role=role, included_from=included_from)
    )


@dc.dataclass(slots=True)
class _Selection:
    """Mutable accumulator and visited set for one include traversal."""

    ordered: list[ConfigSource]
    absent: list[Path]
    seen: set[Path]
    ancestors: frozenset[Path] = frozenset()

    def descend(self, canonical: Path) -> _Selection:
        """Return a selection that shares accumulators but extends the path.

        Returns
        -------
        _Selection
            A view whose ancestor set includes ``canonical``.
        """
        return _Selection(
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
        The include targets, including any absent required or optional ones.
        Callers distinguish absence with their own probe.

    Raises
    ------
    BumpPreflightError
        If a directive is malformed or an include path does not end in
        ``.toml``.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by the partition helper
    targets, missing = _partition_includes(document, config_path)
    return (*targets, *missing)


def _partition_includes(
    document: cabc.Mapping[str, typ.Any],
    config_path: Path,
) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Split include targets into existing files and absent optional ones.

    Returns
    -------
    tuple[tuple[Path, ...], tuple[Path, ...]]
        Existing include targets to traverse, and absent optional targets to
        record. A missing required include is in the first tuple so the read
        that follows reports the standard failure.

    Raises
    ------
    BumpPreflightError
        If a directive is malformed or an include target exists as a
        non-regular file.
    """
    value = document.get(_INCLUDE_KEY)
    if value is None:
        return (), ()
    if isinstance(value, str | bytes) or not isinstance(value, cabc.Sequence):
        message = f"{config_path}: include must be an array of paths or tables"
        raise BumpPreflightError(message)
    targets: list[Path] = []
    absent: list[Path] = []
    for entry in value:
        target, optional = _include_entry(entry, config_path)
        if _include_exists(target):
            targets.append(target)
        elif optional:
            absent.append(target)
        else:
            # A missing required include is reported by the read that follows.
            targets.append(target)
    return tuple(targets), tuple(absent)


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
    if not path_text.endswith(_TOML_SUFFIX):
        message = (
            f"{config_path}: included path must end with {_TOML_SUFFIX}: {path_text}"
        )
        raise BumpPreflightError(message)
    candidate = Path(path_text)
    if not candidate.is_absolute():
        # Cargo resolves an include path against the file that includes it.
        candidate = config_path.parent / candidate
    # Cargo removes ``..`` components lexically before probing the path, so a
    # missing intermediate directory must not hide the file it resolves to.
    return Path(os.path.normpath(candidate))


def examine_or_none(
    path: Path,
    *,
    follow_links: bool = True,
    subject: str = "Cargo configuration",
) -> os.stat_result | None:
    """Return ``path``'s status, or :data:`None` when it does not exist.

    Parameters
    ----------
    path : Path
        File to examine.
    follow_links : bool
        Follow a final symlink with :meth:`Path.stat`; ``False`` uses
        :meth:`Path.lstat` so a link is reported as itself.
    subject : str
        Noun used in the diagnostic that names the file.

    Returns
    -------
    os.stat_result | None
        The status, or :data:`None` for a missing file.

    Raises
    ------
    BumpPreflightError
        If the file cannot be examined for any other reason.
    """
    try:
        return path.stat() if follow_links else path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        message = f"cannot examine {subject} {path}: {exc}"
        raise BumpPreflightError(message) from exc


def _include_exists(path: Path) -> bool:
    """Return whether an include target exists, rejecting a non-regular file."""
    status = examine_or_none(path)
    if status is None:
        return False
    if not stat.S_ISREG(status.st_mode):
        message = f"included Cargo configuration is not a regular file: {path}"
        raise BumpPreflightError(message)
    return True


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
    """
    try:
        return parse_toml(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, TOMLKitError) as exc:
        message = f"cannot read Cargo configuration {config_path}: {exc}"
        raise BumpPreflightError(message) from exc
