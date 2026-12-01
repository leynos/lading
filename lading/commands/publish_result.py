"""Classify one completed ``cargo publish`` invocation.

The publish pipeline owns sequencing and subprocess execution; this module owns
what a completed invocation means. It logs the mode-appropriate success line,
classifies already-published and index-miss outcomes, extracts display-only
registry evidence from a live success, and raises the existing publish errors
for fatal failures.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import typing as typ

from lading.commands.cargo_output_adapter import (
    CargoIndexLookupFailure,
    CargoSubprocessResult,
    is_missing_registry_token_failure,
    parse_already_published_failure,
    parse_index_lookup_failure,
)
from lading.commands.cargo_registry_output import extract_published_registry
from lading.commands.publish_credential_report import format_missing_token_hint
from lading.commands.publish_errors import PublishError, PublishPreflightError
from lading.commands.publish_failure_message import format_cargo_failure_detail
from lading.commands.publish_index_check import (
    _handle_index_missing_version as _raw_handle_index_missing_version,
)
from lading.commands.publish_index_check import _IndexMissingVersionHandling
from lading.commands.publish_outcomes import (
    PhaseResult,
    crate_label,
    registry_label,
)

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from pathlib import Path

    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_execution import _TimedCargoResult
    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)


@dc.dataclass(frozen=True, slots=True)
class PublishExecutionOptions:
    """Runtime flags that affect cargo package/publish invocations.

    Attributes
    ----------
    environ : cabc.Mapping[str, str] | None
        Environment the ``cargo publish`` subprocess inherits, used to explain
        the effective ``CARGO_HOME`` in a missing-token hint. :data:`None`
        captures the process environment at the point the hint is built.
    """

    live: bool
    allow_dirty: bool
    allow_unpublished_workspace_deps: bool = False
    sccache_stats: bool = False
    sccache_stats_json: Path | None = None
    environ: cabc.Mapping[str, str] | None = dc.field(default=None, repr=False)
    locked: bool = False
    verifier: ArchiveVerifier | None = None
    redact: cabc.Callable[[str], str] = str


class PhaseCompletion(typ.NamedTuple):
    """The result of one cargo phase, with any registry Cargo reported."""

    result: PhaseResult
    registry: str | None = None


@dc.dataclass(frozen=True, slots=True)
class PublishResultRequest:
    """One completed Cargo packaging or publication invocation and its context."""

    crate: WorkspaceCrate
    result: _TimedCargoResult
    options: PublishExecutionOptions
    position: str
    plan: PublishPlan
    crate_root: Path


def handle_index_missing_version(
    failure: CargoIndexLookupFailure,
    *,
    plan: PublishPlan,
    options: PublishExecutionOptions,
    crate_display: str | None = None,
) -> None:
    """Delegate using the phase-appropriate error class."""
    error_cls = (
        PublishError if failure.subcommand == "publish" else PublishPreflightError
    )
    _raw_handle_index_missing_version(
        failure,
        handling=_IndexMissingVersionHandling(
            plan=plan,
            allow_unpublished_workspace_deps=options.allow_unpublished_workspace_deps,
            redact=options.redact,
            logger=LOGGER,
            crate_display=crate_display,
        ),
        error_cls=error_cls,
    )


def handle_package_failure(request: PublishResultRequest) -> PhaseCompletion:
    """Classify a failed package using its raw output."""
    crate, result, options = request.crate, request.result, request.options
    label = crate_label(crate)
    cargo_result = CargoSubprocessResult(result.exit_code, *result.streams)
    lookup_failure = parse_index_lookup_failure(
        crate_name=crate.name,
        subcommand="package",
        result=cargo_result,
    )
    if lookup_failure is not None:
        handle_index_missing_version(
            lookup_failure,
            plan=request.plan,
            options=options,
            crate_display=label,
        )
        if options.verifier is not None:
            options.verifier.mark_unverified(
                crate, "cargo package was downgraded to a warning; no archive built"
            )
        return PhaseCompletion(PhaseResult.DOWNGRADED)
    message = format_cargo_failure_detail(
        "package", label, cargo_result, redact=options.redact
    )
    LOGGER.error(message)
    raise PublishPreflightError(message)


def _live_registry(request: PublishResultRequest) -> str | None:
    """Return the registry evidence for a successful live publish."""
    if not request.options.live:
        return None
    result = request.result
    crate = request.crate
    return extract_published_registry(
        crate_name=crate.name,
        crate_version=crate.version,
        result=CargoSubprocessResult(
            exit_code=result.exit_code,
            stdout=result.stdout,
            stderr=result.stderr,
        ),
    )


def _log_publish_success(request: PublishResultRequest, registry: str | None) -> None:
    """Log the mode-appropriate publish success line."""
    label = crate_label(request.crate)
    if request.options.live:
        LOGGER.info(
            "Successfully published crate %s to %s (%s) in %.1fs",
            label,
            registry_label(registry),
            request.position,
            request.result.elapsed_seconds,
        )
        return
    LOGGER.info(
        "Dry-run publish succeeded for crate %s (%s) in %.1fs; %s",
        label,
        request.position,
        request.result.elapsed_seconds,
        registry_label(None),
    )


def _handle_existing_version(request: PublishResultRequest) -> PhaseCompletion:
    """Confirm the published archive when the run expects a digest."""
    verifier = request.options.verifier
    if verifier is not None:
        verifier.confirm_already_published(request.crate)
    LOGGER.warning(
        "Crate %s is already published at %s; skipping",
        crate_label(request.crate),
        registry_label(None),
    )
    return PhaseCompletion(PhaseResult.ALREADY_PUBLISHED)


def _handle_publish_index_miss(
    request: PublishResultRequest, failure: CargoIndexLookupFailure
) -> PhaseCompletion:
    """Apply the in-plan dry-run override before marking the archive unverified."""
    handle_index_missing_version(
        failure,
        plan=request.plan,
        options=request.options,
        crate_display=crate_label(request.crate),
    )
    verifier = request.options.verifier
    if verifier is not None:
        verifier.mark_unverified(
            request.crate, "cargo publish --dry-run was downgraded to a warning"
        )
    return PhaseCompletion(PhaseResult.DOWNGRADED)


def _handle_publish_failure(request: PublishResultRequest) -> PhaseCompletion:
    """Classify a non-zero ``cargo publish`` result."""
    crate = request.crate
    result = request.result
    cargo_result = CargoSubprocessResult(
        exit_code=result.exit_code,
        stdout=result.stdout,
        stderr=result.stderr,
    )
    if parse_already_published_failure(cargo_result) is not None:
        return _handle_existing_version(request)
    lookup_failure = parse_index_lookup_failure(
        crate_name=crate.name,
        subcommand="publish",
        result=cargo_result,
    )
    if lookup_failure is not None:
        return _handle_publish_index_miss(request, lookup_failure)

    message = format_cargo_failure_detail(
        "publish", crate_label(crate), cargo_result, redact=request.options.redact
    )
    if request.options.live and is_missing_registry_token_failure(cargo_result):
        environ = (
            os.environ if request.options.environ is None else request.options.environ
        )
        hint = format_missing_token_hint(request.crate_root, environ)
        message = f"{message}\n\n{request.options.redact(hint)}"
    LOGGER.error(message)
    raise PublishError(message)


def handle_publish_result(request: PublishResultRequest) -> PhaseCompletion:
    """Handle a completed ``cargo publish`` invocation."""
    if request.result.exit_code != 0:
        return _handle_publish_failure(request)
    registry = _live_registry(request)
    _log_publish_success(request, registry)
    return PhaseCompletion(PhaseResult.SUCCEEDED, registry)


__all__ = [
    "PhaseCompletion",
    "PublishExecutionOptions",
    "PublishResultRequest",
    "handle_index_missing_version",
    "handle_publish_result",
]
