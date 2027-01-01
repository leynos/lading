"""Record the digests of the archives a publication would upload.

``lading publish --record-digests`` stages and rewrites the workspace exactly
as a publish does, then runs this module in place of the publication pipeline.
It packages every publishable crate in one ``cargo package`` invocation, so a
crate can depend on a sibling version that is not on crates.io yet, hashes each
archive and writes them in the format ``--expect-digests`` reads. It takes the
same Cargo flags as the pipeline and never runs ``cargo publish``.
"""

import dataclasses as dc
import logging
import typing as typ

from lading.commands import publish_cargo_phase, publish_execution, publish_pipeline
from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.publish_digest_files import sha256_file, write_digests
from lading.commands.publish_digests import crate_archive_filename
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    ExpectedDigestsError,
    PublishPreflightError,
)
from lading.commands.publish_failure_message import format_cargo_failure_detail
from lading.commands.publish_outcomes import PhaseResult, crate_label
from lading.commands.publish_result import PhaseCompletion
from lading.commands.publish_staging_tree import resolve_staged_crate_root
from lading.commands.publish_target_dir import archive_paths

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from lading.commands.publish_options import (
        PublishExecutionOptions,
        PublishOptions,
        _DispatchRequest,
    )
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


def record_path(options: PublishOptions, root: Path) -> Path | None:
    """Resolve ``--record-digests`` against the workspace root, if given."""
    return None if options.record_digests is None else root / options.record_digests


@dc.dataclass(frozen=True, slots=True)
class RecordedDigests:
    """What a recording run wrote.

    Attributes
    ----------
    path : Path
        The digest file.
    digests : Mapping[str, str]
        Digests keyed by archive file name, in the order written.
    """

    path: Path
    digests: cabc.Mapping[str, str]


def dispatch(request: _DispatchRequest) -> RecordedDigests | None:
    """Record digests when asked, otherwise run the publication pipeline.

    Returns
    -------
    RecordedDigests | None
        What was recorded, or ``None`` when publishing.
    """
    if request.options.record_digests is not None:
        return package_and_record(request)
    publish_pipeline.dispatch_publication(request)
    return None


def package_and_record(request: _DispatchRequest) -> RecordedDigests:
    """Package the staged crates and write their digest file.

    Parameters
    ----------
    request : _DispatchRequest
        The plan, staged workspace, execution flags and runner. The flags must
        name the digest file and a private Cargo output directory.

    Returns
    -------
    RecordedDigests
        The file written and each digest in it.

    Raises
    ------
    ExpectedDigestsError
        If a publishable crate has Cargo configuration below the workspace
        root, which one packaging run from the root would not read.
    ArchiveUnavailableError
        If an archive is missing or unreadable. A failing ``cargo package``
        and an unwritable file propagate their own publish errors. No file is
        written in any of those cases.
    """  # ruff: ignore[extraneous-docstring-exception] -- member config refusal
    options = request.options
    path = options.record_digests
    if path is None or options.archive_output is None:
        message = "Recording digests needs a file and a private Cargo output"
        raise ArchiveUnavailableError(message)
    _refuse_member_config(request)
    _package_together(request)
    digests = {
        crate_archive_filename(crate): _archive_digest(crate, options.archive_output)
        for crate in request.plan.publishable
    }
    write_digests(path, digests, redact=options.redact)
    LOGGER.info("Recorded %d archive digests to %s", len(digests), path)
    return RecordedDigests(path, digests)


def _refuse_member_config(request: _DispatchRequest) -> None:
    """Refuse Cargo configuration that only a publish would read.

    A publish runs Cargo from each crate root, so Cargo reads configuration
    there and in the directories above it. Recording runs once from the
    workspace root, which skips everything below it.

    Raises
    ------
    ExpectedDigestsError
        If a publishable crate reads a file the recording run would not.
    """
    staging_root = request.preparation.staging_root
    for crate in request.plan.publishable:
        root = resolve_staged_crate_root(crate, request.plan, staging_root)
        config = next(_config_below(staging_root, root), None)
        if config is None:
            continue
        message = (
            "--record-digests packages from the workspace root and would "
            "ignore the Cargo configuration "
            f"{config.relative_to(staging_root).as_posix()} that publishing "
            f"{crate.name} reads. Move the settings to the workspace root."
        )
        raise ExpectedDigestsError(message)


def _config_below(staging_root: Path, crate_root: Path) -> cabc.Iterator[Path]:
    """Yield Cargo configuration from ``crate_root`` up to, not at, the root.

    Yields
    ------
    Path
        Each configuration file found, nearest to the crate first.
    """
    for directory in (crate_root, *crate_root.parents):
        if directory == staging_root:
            return
        for name in ("config", "config.toml"):
            config = directory / ".cargo" / name
            if config.exists():
                yield config


def _package_together(request: _DispatchRequest) -> None:
    """Package every publishable crate and record the phase on the ledger."""
    crates = request.plan.publishable
    # With no ``-p`` Cargo would package the whole workspace, unpublishable
    # crates included.
    if not crates:
        LOGGER.warning("No publishable crates; the digest file will be empty")
        return
    labels = ", ".join(crate_label(crate) for crate in crates)
    for crate in crates:
        publish_cargo_phase.begin_phase(request.ledger, crate, "package")
    LOGGER.info("Running cargo package for %s", labels)
    result = publish_cargo_phase.run_workspace_package(
        publish_cargo_phase.CargoContext(request.options, request.runner),
        request.preparation.staging_root,
        tuple(crate.name for crate in crates),
        workspace_root=request.plan.workspace_root,
    )
    _require_success(result, labels, request.options)
    for crate in crates:
        publish_cargo_phase.record_phase(
            request.ledger,
            crate,
            "package",
            PhaseCompletion(PhaseResult.SUCCEEDED),
        )


def _require_success(
    result: publish_execution._TimedCargoResult,
    labels: str,
    options: PublishExecutionOptions,
) -> None:
    """Report a failed ``cargo package`` as a publish failure."""
    if result.exit_code == 0:
        return
    message = format_cargo_failure_detail(
        "package",
        labels,
        CargoSubprocessResult(result.exit_code, *result.streams),
        redact=options.redact,
    )
    raise PublishPreflightError(message)


def _archive_digest(crate: WorkspaceCrate, output: Path) -> str:
    """Hash the archive Cargo wrote for ``crate`` in the private output."""
    archive = archive_paths(output, crate_archive_filename(crate), publishing=False)[0]
    try:
        return sha256_file(archive)
    except OSError as exc:
        message = f"Cannot read the archive cargo package wrote at {archive}: {exc}"
        raise ArchiveUnavailableError(message) from exc
