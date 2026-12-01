"""Find where Cargo writes a crate's packaged archive.

Cargo metadata reports the target directory for the output of ``cargo package``
and the build directory for the file ``cargo publish`` sends to the registry.
``CargoTargetLocator`` resolves both per crate root to account for per-member
Cargo configuration and independent build and target directories.

Examples
--------
>>> locator = CargoTargetLocator(
...     lambda command, **_: (0, '{"target_directory": "/t"}', "")
... )
>>> str(locator.load_and_cache(Path("/ws/alpha")).target)
'/t'
"""

import collections.abc as cabc
import dataclasses as dc
import json
import typing as typ
from pathlib import Path

from lading.commands.publish_errors import ArchiveUnavailableError
from lading.utils.process import selected_command_output

if typ.TYPE_CHECKING:
    from lading.runtime import CommandRunner

_METADATA_COMMAND = ("cargo", "metadata", "--format-version", "1", "--no-deps")


@dc.dataclass(frozen=True, slots=True)
class CargoOutputDirectories:
    """Cargo's artifact and intermediate build directories for one crate."""

    target: Path
    build: Path

    def archive_paths(self, filename: str, *, publishing: bool) -> tuple[Path, ...]:
        """Return candidate archive paths for the Cargo subcommand.

        Returns
        -------
        tuple[Path, ...]
            The packaged artifact path or the modern and historical publication
            paths. Publication checks use file changes to identify the output.
        """
        if not publishing:
            return (self.target / "package" / filename,)
        package = self.build / "package"
        return package / "tmp-crate" / filename, package / filename


@dc.dataclass(slots=True)
class CargoTargetLocator:
    """Resolve and remember Cargo's target and build directories per crate.

    Parameters
    ----------
    runner : CommandRunner
        Runs ``cargo metadata`` in the crate root.
    redact : Callable[[str], str]
        Transform raw output before formatting a lookup failure.
    """

    runner: CommandRunner
    redact: cabc.Callable[[str], str] = str
    _cache: dict[Path, CargoOutputDirectories] = dc.field(
        default_factory=dict, init=False
    )

    def load_and_cache(self, crate_root: Path) -> CargoOutputDirectories:
        """Run Cargo metadata on a cache miss and cache its usable paths.

        Failed subprocess calls or invalid metadata leave the cache unchanged.

        Returns
        -------
        CargoOutputDirectories
            The target and build directories Cargo uses.

        Raises
        ------
        ArchiveUnavailableError
            If Cargo does not supply usable output directories.
        """
        if crate_root not in self._cache:
            result = _query_cargo_directories(self.runner, crate_root)
            if isinstance(result, _CargoDirectoryFailure):
                raise ArchiveUnavailableError(
                    _directory_failure_message(result, self.redact)
                ) from result.cause
            self._cache[crate_root] = result
        return self._cache[crate_root]


@dc.dataclass(frozen=True, slots=True)
class _CargoDirectoryFailure:
    """Raw information to display safely when directory lookup fails."""

    exit_code: int
    detail: str = dc.field(repr=False)
    cause: Exception | None = dc.field(default=None, repr=False)


def _directory_failure_message(
    failure: _CargoDirectoryFailure, redact: cabc.Callable[[str], str]
) -> str:
    """Describe the failure after redacting and shortening the text."""
    detail = redact(failure.detail).strip()[:200]
    return (
        "Cannot find the Cargo target directory and build directory for the "
        f"archive (cargo metadata exited {failure.exit_code}): {detail}"
    )


def _query_cargo_directories(
    runner: CommandRunner, crate_root: Path
) -> CargoOutputDirectories | _CargoDirectoryFailure:
    """Read the output directories or return why Cargo's answer was unusable."""
    exit_code, stdout, stderr = runner(
        _METADATA_COMMAND, cwd=crate_root, env=None, echo_stdout=False
    )
    if exit_code != 0:
        return _CargoDirectoryFailure(
            exit_code, selected_command_output(stdout, stderr)
        )
    try:
        metadata = json.loads(stdout)
        target = Path(metadata["target_directory"])
        build = metadata.get("build_directory")
        return CargoOutputDirectories(target, target if build is None else Path(build))
    except (ValueError, KeyError, TypeError) as exc:
        return _CargoDirectoryFailure(
            exit_code, selected_command_output(stdout, stderr), exc
        )


#: Identity and change times used to reject an archive left by an earlier command.
type ArchiveStamp = tuple[int, int, int, int, int]


def archive_stamp(path: Path) -> ArchiveStamp | None:
    """Return the file identity and change times.

    Returns
    -------
    ArchiveStamp | None
        The existing archive's stamp, or ``None`` when the path is absent.

    Raises
    ------
    ArchiveUnavailableError
        If the path cannot be inspected.
    """
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        message = f"Cannot inspect the archive at {path}: {exc}"
        raise ArchiveUnavailableError(message) from exc
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


#: Candidate output files and their state before Cargo ran.
type ArchiveSnapshot = tuple[tuple[Path, ArchiveStamp | None], ...]


def select_fresh_archive(
    previous: ArchiveSnapshot,
    *,
    stamp: cabc.Callable[[Path], ArchiveStamp | None] = archive_stamp,
) -> tuple[Path, ArchiveStamp]:
    """Find the only candidate archive Cargo created or changed.

    Returns
    -------
    tuple[Path, ArchiveStamp]
        The selected archive and the stamp observed during selection.

    Raises
    ------
    ArchiveUnavailableError
        If none of the candidates changed, or more than one changed.
    """
    changed = [
        (path, after)
        for path, before in previous
        if (after := stamp(path)) is not None and after != before
    ]
    if len(changed) == 1:
        return changed[0]
    candidates = ", ".join(str(path) for path, _before in previous)
    if changed:
        message = f"Cargo produced multiple possible archives at {candidates}"
    else:
        message = (
            f"Cargo produced no fresh archive at {candidates} "
            "(existing archive unchanged or missing)"
        )
    raise ArchiveUnavailableError(message)
