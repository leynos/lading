"""Record the digests of the archives a publication would upload.

``lading publish --record-digests`` stages and rewrites the workspace exactly
as a publish does, then runs this module in place of the publication pipeline.
It packages every publishable crate in one ``cargo package`` invocation, so a
crate can depend on a sibling version that is not on crates.io yet, hashes each
archive and writes them in the format ``--expect-digests`` reads. It takes the
same Cargo flags as the pipeline and never runs ``cargo publish``.
"""

import logging
import typing as typ

from lading.commands import publish_execution, publish_pipeline
from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.publish_digest_files import sha256_file, write_digests
from lading.commands.publish_digests import crate_archive_filename
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    PublishPreflightError,
)
from lading.commands.publish_failure_message import format_cargo_failure_detail
from lading.commands.publish_outcomes import PhaseResult, crate_label
from lading.commands.publish_sccache import create_session
from lading.commands.publish_target_dir import archive_paths

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_options import _DispatchRequest
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


def package_and_record(request: _DispatchRequest) -> tuple[str, ...]:
    """Package the staged crates and write their digest file.

    Parameters
    ----------
    request : _DispatchRequest
        The plan, staged workspace, execution flags and runner. The flags must
        name the digest file and a private Cargo output directory.

    Returns
    -------
    tuple[str, ...]
        Summary lines naming the file and each digest written.

    Raises
    ------
    ArchiveUnavailableError
        If an archive is missing or unreadable. A failing ``cargo package``
        and an unwritable file propagate their own publish errors. No file is
        written in any of those cases.
    """
    options = request.options
    path = options.record_digests
    if path is None or options.archive_output is None:
        message = "Recording digests needs a file and a private Cargo output"
        raise ArchiveUnavailableError(message)
    _package_together(request)
    digests = {
        crate_archive_filename(crate): _archive_digest(crate, options.archive_output)
        for crate in request.plan.publishable
    }
    write_digests(path, digests, redact=options.redact)
    LOGGER.info("Recorded %d archive digests to %s", len(digests), path)
    header = f"Archive digests recorded to {path}:"
    return (header, *(f"- {name} {digest}" for name, digest in digests.items()))


def _package_together(request: _DispatchRequest) -> None:
    """Run one ``cargo package`` over every publishable crate."""
    plan, options = request.plan, request.options
    crates = plan.publishable
    # With no ``-p`` Cargo would package the whole workspace, unpublishable
    # crates included.
    if not crates:
        LOGGER.warning("No publishable crates; the digest file will be empty")
        return
    staging_root = request.preparation.staging_root
    command = (
        "cargo",
        "package",
        *publish_pipeline._cargo_flags(options, staging_root),
        *(token for crate in crates for token in ("-p", crate.name)),
    )
    sccache = create_session(
        options, runner=request.runner, workspace_root=plan.workspace_root
    )
    if sccache is not None:
        sccache.begin()
    state = publish_pipeline._PublicationPipelineState(
        plan,
        request.preparation,
        options,
        sccache=sccache,
        ledger=request.ledger,
    )
    labels = ", ".join(crate_label(crate) for crate in crates)
    for crate in crates:
        publish_pipeline._begin_phase(state, crate, "package")
    LOGGER.info("Running cargo package for %s", labels)
    try:
        result = publish_pipeline._run_recorded_cargo(
            publish_execution._CargoInvocation(command, staging_root, "workspace"),
            state,
            runner=request.runner,
        )
    finally:
        if sccache is not None:
            sccache.finish()
    if result.exit_code != 0:
        message = format_cargo_failure_detail(
            "package",
            labels,
            CargoSubprocessResult(result.exit_code, *result.streams),
            redact=options.redact,
        )
        LOGGER.error(message)
        raise PublishPreflightError(message)
    if request.ledger is not None:
        for crate in crates:
            request.ledger.complete_phase(crate, "package", PhaseResult.SUCCEEDED)


def _archive_digest(crate: WorkspaceCrate, output: Path) -> str:
    """Hash the archive Cargo wrote for ``crate`` in the private output."""
    archive = archive_paths(output, crate_archive_filename(crate), publishing=False)[0]
    try:
        return sha256_file(archive)
    except OSError as exc:
        message = f"Cannot read the archive cargo package wrote at {archive}: {exc}"
        raise ArchiveUnavailableError(message) from exc
