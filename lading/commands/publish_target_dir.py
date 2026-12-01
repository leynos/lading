"""Isolate and identify archives created by checked Cargo commands.

Create a private output directory next to the staged workspace and
give the pipeline its Cargo flags. The verifier uses the archive
paths and file stamps to confirm that each command produced fresh output.
"""

import collections.abc as cabc
import contextlib
import json
import logging
import os
import tempfile
from pathlib import Path

from lading.commands.publish_errors import ArchiveUnavailableError
from lading.commands.publish_staging_cleanup import (
    remove_staged_tree_or_report,
    track_staging_root,
)

LOGGER = logging.getLogger(__name__)


@contextlib.contextmanager
def private_output(
    parent: Path, *, checked: bool, cleanup: bool
) -> cabc.Generator[Path | None]:
    """Provide a run-owned output directory alongside the staged workspace.

    Cargo can include intermediate files under the package source tree even
    with a target override, so keep the output outside the workspace copy.

    Yields
    ------
    Path | None
        The private output directory for a checked run.

    Raises
    ------
    ArchiveUnavailableError
        If the directory cannot be created.
    """
    if not checked:
        yield None
        return
    try:
        output = Path(tempfile.mkdtemp(prefix=".lading-cargo-", dir=parent))
    except OSError as exc:
        message = f"Cannot create private Cargo output in {parent}: {exc}"
        raise ArchiveUnavailableError(message) from exc
    if cleanup:
        track_staging_root(output)
    else:
        LOGGER.info("Keeping checked Cargo output at %s", output)
    try:
        yield output
    finally:
        if cleanup:
            remove_staged_tree_or_report(output)


def output_flags(directory: Path, *, cwd: Path) -> tuple[str, ...]:
    """Set Cargo's target and build directories for checked runs."""
    # Cargo interpolates braces in build.build-dir. A relative path climbs
    # out of the workspace, so literal braces in its ancestors stay unparsed.
    build_dir = json.dumps(os.path.relpath(directory, start=cwd), ensure_ascii=False)
    return ("--target-dir", str(directory), "--config", f"build.build-dir={build_dir}")


def archive_paths(
    directory: Path, filename: str, *, publishing: bool
) -> tuple[Path, ...]:
    """Return the package archive or the two supported publish layouts."""
    package = directory / "package"
    final = package / filename
    return (package / "tmp-crate" / filename, final) if publishing else (final,)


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
