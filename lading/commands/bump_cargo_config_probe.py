"""Probe the directories and files Cargo reads configuration from.

Cargo merges configuration from every ancestor of its working directory, the
ambient ``CARGO_HOME``, and the top-level ``include`` key of each file it
selects. This module owns the filesystem half of that discovery: where Cargo
probes, which file in a probe directory it selects, and how one selected file is
read once into both its parsed document and a content digest. The include
grammar and traversal live in :mod:`lading.commands.bump_cargo_config_sources`.

Parsing a file and digesting its bytes from one read is deliberate: a trust
snapshot that recorded the include graph from one read and a digest from another
could pass a later freshness check while the file on disk names an include the
preflight never inspected.

Files are parsed with ``tomlkit`` because Cargo accepts TOML 1.1 syntax such as
multiline inline tables, which Python 3.14's ``tomllib`` rejects.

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
import hashlib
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
    "load_source",
    "source_paths",
]

_CONFIG_NAME = "config"
_CONFIG_TOML_NAME = "config.toml"

#: Upper bound on a configuration file's size. Cargo configuration is small; a
#: file beyond this is not a genuine configuration, and reading it whole before
#: the approval check would let an untrusted checkout exhaust memory.
MAX_CONFIG_BYTES: typ.Final[int] = 1 << 20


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
    digest : str
        SHA-256 of the exact bytes parsed into ``document``. A later freshness
        check compares this digest, so a change between the include-graph read
        and the digest read cannot slip through.
    document : cabc.Mapping[str, typ.Any]
        The parsed TOML document read from the same bytes as ``digest``.
    """

    path: Path
    role: str
    included_from: Path | None = None
    digest: str = ""
    document: cabc.Mapping[str, typ.Any] = dc.field(default_factory=dict, repr=False)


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
    *,
    resolve_home: bool = True,
) -> CargoConfigCandidates:
    """Return the directories Cargo probes for configuration.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root.
    environ : cabc.Mapping[str, str]
        Environment used to resolve ``CARGO_HOME``.
    resolve_home : bool
        Resolve the ambient Cargo home. A confined bump excludes that layer, so
        it passes ``False`` and the home is set to a placeholder without calling
        ``Path.home()``, which would fail on an account with no resolvable home.

    Returns
    -------
    CargoConfigCandidates
        The workspace-and-ancestor chain, the Cargo home, and the Unix system
        directory.
    """
    workspace = (workspace_root, *workspace_root.parents)
    home = cargo_home(workspace_root, environ) if resolve_home else Path()
    return CargoConfigCandidates(
        workspace=workspace,
        home=home,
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
        The first existing candidate: the extensionless ``config`` when present,
        otherwise ``config.toml``, otherwise :data:`None`. The legacy spelling
        wins because Cargo prefers it and ignores the other file when both
        exist, so selection stops at the first existing candidate and never
        examines the one Cargo ignores.

    Raises
    ------
    BumpPreflightError
        If the selected candidate exists but cannot be examined, or exists as a
        non-regular file.
    """
    for name in (_CONFIG_NAME, _CONFIG_TOML_NAME):
        candidate = directory / name
        status = examine_or_none(candidate)
        if status is None:
            continue
        if not stat.S_ISREG(status.st_mode):
            message = f"Cargo configuration is not a regular file: {candidate}"
            raise BumpPreflightError(message)
        return candidate
    return None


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


def load_source(config_path: Path) -> tuple[cabc.Mapping[str, typ.Any], str]:
    """Read ``config_path`` once into its parsed document and a digest.

    The read is bounded before parsing: source selection runs before the
    approval check, so an oversized regular file named ``config`` in an
    untrusted checkout must not be read whole into memory.

    Parameters
    ----------
    config_path : Path
        Configuration file to read.

    Returns
    -------
    tuple[cabc.Mapping[str, typ.Any], str]
        The parsed TOML document, and the SHA-256 digest of the exact bytes it
        was parsed from.

    Raises
    ------
    BumpPreflightError
        If the file cannot be examined or read, exceeds the size bound, cannot
        be decoded, or is not valid TOML.
    """
    raw = _read_bounded(config_path)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        message = f"cannot read Cargo configuration {config_path}: {exc}"
        raise BumpPreflightError(message) from exc
    try:
        document = parse_toml(text)
    except TOMLKitError as exc:
        message = f"cannot read Cargo configuration {config_path}: {exc}"
        raise BumpPreflightError(message) from exc
    return document, hashlib.sha256(raw).hexdigest()


def _read_bounded(config_path: Path) -> bytes:
    """Read at most :data:`MAX_CONFIG_BYTES` from one opened handle.

    The bound is enforced on the opened handle rather than a preceding
    ``stat``, so a file replaced between check and read cannot be read to an
    unbounded end: at most one byte past the bound is read, purely to detect an
    oversized file.

    Returns
    -------
    bytes
        The file's bytes, which are no longer than the bound.

    Raises
    ------
    BumpPreflightError
        If the file cannot be opened or read, or exceeds the bound.
    """
    try:
        with config_path.open("rb") as handle:
            raw = handle.read(MAX_CONFIG_BYTES + 1)
    except OSError as exc:
        message = f"cannot read Cargo configuration {config_path}: {exc}"
        raise BumpPreflightError(message) from exc
    if len(raw) > MAX_CONFIG_BYTES:
        message = (
            f"Cargo configuration {config_path} is larger than the "
            f"{MAX_CONFIG_BYTES}-byte bound a bump will read"
        )
        raise BumpPreflightError(message)
    return raw


def is_regular_file(path: Path, *, subject: str) -> bool:
    """Return whether ``path`` is a regular file, refusing a present other kind.

    Parameters
    ----------
    path : Path
        File to examine.
    subject : str
        Noun used in the diagnostic that names the file.

    Returns
    -------
    bool
        ``True`` when a regular file exists at ``path``; ``False`` when nothing
        is there.

    Raises
    ------
    BumpPreflightError
        If something exists at ``path`` but is not a regular file.
    """
    status = examine_or_none(path, subject=subject)
    if status is None:
        return False
    if not stat.S_ISREG(status.st_mode):
        message = f"{subject} is not a regular file: {path}"
        raise BumpPreflightError(message)
    return True
