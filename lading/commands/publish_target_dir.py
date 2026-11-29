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
>>> str(locator(Path("/ws/alpha")).target)
'/t'
"""

import dataclasses as dc
import json
import typing as typ
from pathlib import Path

from lading.commands.publish_errors import ArchiveUnavailableError
from lading.utils.process import command_detail
from lading.utils.secret_scope import active_secrets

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
    """

    runner: CommandRunner
    _cache: dict[Path, CargoOutputDirectories] = dc.field(
        default_factory=dict, init=False
    )

    def __call__(self, crate_root: Path) -> CargoOutputDirectories:
        """Return Cargo's output directories for one crate, asking Cargo once.

        Returns
        -------
        CargoOutputDirectories
            The target and build directories Cargo uses.
        """
        if crate_root not in self._cache:
            self._cache[crate_root] = self._ask(crate_root)
        return self._cache[crate_root]

    def _ask(self, crate_root: Path) -> CargoOutputDirectories:
        """Run ``cargo metadata`` in ``crate_root`` and read its output directories."""
        # The JSON is read here, not shown: echoing it would bury the publish
        # log under the whole workspace's metadata for every crate.
        exit_code, stdout, stderr = self.runner(
            _METADATA_COMMAND, cwd=crate_root, env=None, echo_stdout=False
        )
        try:
            metadata = json.loads(stdout)
            target = Path(metadata["target_directory"])
            build = metadata.get("build_directory")
            return CargoOutputDirectories(
                target, target if build is None else Path(build)
            )
        except (ValueError, KeyError, TypeError) as exc:
            # Redacted before it is cut: a sink that hid the secret later
            # would find only a fragment of it, and leave that showing.
            detail = command_detail(stdout, stderr, secrets=active_secrets())
            message = (
                "Cannot find the Cargo target directory and build directory for the "
                f"archive (cargo metadata exited {exit_code}): {detail[:200]}"
            )
            raise ArchiveUnavailableError(message) from exc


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


def fresh_archive_path(previous: ArchiveSnapshot) -> Path:
    """Find the only candidate archive Cargo created or changed.

    Returns
    -------
    Path
        The archive to hash after the command completes.

    Raises
    ------
    ArchiveUnavailableError
        If none of the candidates changed, or more than one changed.
    """
    changed = [
        path
        for path, before in previous
        if (after := archive_stamp(path)) is not None and after != before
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
