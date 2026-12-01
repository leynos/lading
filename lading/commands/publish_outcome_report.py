"""Report one publish run's per-crate outcomes.

The module separates a pure report query from pure renderers and one command:

* :func:`build_report` turns the plan, ledger, mode and error into a
  :class:`PublishOutcomeReport` without logging, metrics, or I/O.
* :func:`format_summary_lines` and :func:`render_json_payload` render that
  value as log lines and a JSON-ready mapping.
* :class:`PublishOutcomeFinalizer` is the only command. Its ``emit`` method
  logs the summary, records the ``publish.crate`` counters, and writes the
  optional JSON report. Counter and writer sinks are injectable with the
  process metric registry and atomic writer as defaults.

The run finalizer is owned by :func:`lading.commands.publish.run`. It runs in a
``finally`` block after staging cleanup, so a failed run still gets a summary.
SIGTERM and hard termination cannot produce one, and a CLI workspace-discovery
failure happens before ``run`` is entered.
"""

import collections
import collections.abc as cabc
import dataclasses as dc
import typing as typ

from lading.commands.publish_outcomes import (
    CrateOutcome,
    crate_label,
    registry_label,
)

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.commands.publish_outcomes import CrateRecord, PublishLedger
    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

# One increment per planned crate, labelled by crate name and final outcome.
PUBLISH_CRATE_METRIC = "publish.crate"

# The JSON report is a versioned contract for release automation. Bump it when
# a field changes meaning or is removed; additive fields do not require a bump.
SCHEMA_VERSION = 1

PLAN_UNAVAILABLE_MESSAGE = (
    "publish plan unavailable; staging and per-crate publication were not reached"
)

_OUTCOME_ORDER: tuple[CrateOutcome, ...] = tuple(CrateOutcome)
_OUTCOME_HEADINGS: dict[CrateOutcome, str] = {
    CrateOutcome.PUBLISHED: "Published",
    CrateOutcome.DRY_RUN_OK: "Dry-run OK",
    CrateOutcome.ALREADY_PUBLISHED: "Already published",
    CrateOutcome.DRY_RUN_DOWNGRADED: "Dry-run downgraded",
    CrateOutcome.FAILED: "Failed",
    CrateOutcome.NOT_ATTEMPTED: "Not attempted",
}


class CrateOutcomeEntry(typ.NamedTuple):
    """One crate record paired with its derived outcome."""

    record: CrateRecord
    outcome: CrateOutcome


@dc.dataclass(frozen=True, slots=True)
class PublishOutcomeReport:
    """Pure report value for one publish run.

    Attributes
    ----------
    mode : str
        ``live`` or ``dry-run``.
    status : str
        ``succeeded`` or ``failed``.
    plan_available : bool
        Whether planning produced a ledger to report on.
    error : str | None
        The failing error's text, or :data:`None` on success.
    entries : tuple[CrateOutcomeEntry, ...]
        One entry per planned crate, in plan order.
    counts : dict[CrateOutcome, int]
        The count for every outcome category, including zero categories.
    skipped_manifest : tuple[WorkspaceCrate, ...]
        Crates skipped because their manifest sets ``publish = false``.
    skipped_configuration : tuple[WorkspaceCrate, ...]
        Crates excluded by ``publish.exclude``.
    """

    mode: str
    status: str
    plan_available: bool
    error: str | None
    entries: tuple[CrateOutcomeEntry, ...]
    counts: dict[CrateOutcome, int]
    skipped_manifest: tuple[WorkspaceCrate, ...]
    skipped_configuration: tuple[WorkspaceCrate, ...]


def _mode(*, live: bool) -> str:
    """Return the report's mode label."""
    return "live" if live else "dry-run"


def _status(error: BaseException | None) -> str:
    """Return ``succeeded`` or ``failed`` for ``error``."""
    return "succeeded" if error is None else "failed"


def _outcome_counts(
    outcomes: cabc.Iterable[CrateOutcome],
) -> dict[CrateOutcome, int]:
    """Count outcomes by category, including zero categories."""
    counts = dict.fromkeys(_OUTCOME_ORDER, 0)
    counts.update(collections.Counter(outcomes))
    return counts


def build_report(
    *,
    plan: PublishPlan | None,
    ledger: PublishLedger | None,
    live: bool,
    error: BaseException | None,
) -> PublishOutcomeReport:
    """Build the pure report value for one publish run.

    Parameters
    ----------
    plan : PublishPlan | None
        The run's publication plan, or :data:`None` when planning was never
        reached.
    ledger : PublishLedger | None
        The run's outcome ledger, or :data:`None` when planning was never
        reached.
    live : bool
        Whether the run publishes for real rather than dry-running. Used when
        no ledger exists to carry the mode.
    error : BaseException | None
        The exception that ended the run, or :data:`None` on success.

    Returns
    -------
    PublishOutcomeReport
        A report value that reflects the ledger exactly once. The query
        performs no logging, metrics, or I/O and does not mutate its inputs.
    """
    live_mode = live if ledger is None else ledger.live
    if plan is None or ledger is None:
        return PublishOutcomeReport(
            mode=_mode(live=live_mode),
            status=_status(error),
            plan_available=False,
            error=None if error is None else str(error),
            entries=(),
            counts=dict.fromkeys(_OUTCOME_ORDER, 0),
            skipped_manifest=(),
            skipped_configuration=(),
        )
    outcomes = ledger.final_outcomes()
    entries = tuple(map(CrateOutcomeEntry, ledger.records, outcomes, strict=True))
    return PublishOutcomeReport(
        mode=_mode(live=live_mode),
        status=_status(error),
        plan_available=True,
        error=None if error is None else str(error),
        entries=entries,
        counts=_outcome_counts(outcomes),
        skipped_manifest=plan.skipped_manifest,
        skipped_configuration=plan.skipped_configuration,
    )


def _format_counts(counts: cabc.Mapping[CrateOutcome, int]) -> str:
    """Render the header's stable ``outcome=count`` sequence."""
    return " ".join(f"{outcome.value}={counts[outcome]}" for outcome in _OUTCOME_ORDER)


def _format_entry(entry: CrateOutcomeEntry) -> str:
    """Render one crate in a summary group."""
    label = crate_label(entry.record.crate)
    if entry.outcome is not CrateOutcome.FAILED:
        return label
    detail = f": {entry.record.detail}" if entry.record.detail is not None else ""
    return f"{label} ({registry_label(entry.record.registry)}){detail}"


def _skip_lines(report: PublishOutcomeReport) -> list[str]:
    """Render plan-time skips separately from per-crate outcomes."""
    lines: list[str] = []
    for heading, crates in (
        ("Skipped (publish = false)", report.skipped_manifest),
        ("Skipped via publish.exclude", report.skipped_configuration),
    ):
        labels = [crate_label(crate) for crate in crates]
        if labels:
            lines.append(f"{heading} ({len(labels)}): {', '.join(labels)}")
    return lines


def _plan_unavailable_lines(report: PublishOutcomeReport) -> list[str]:
    """Render the plan-unavailable message."""
    if report.error is None:
        return [PLAN_UNAVAILABLE_MESSAGE]
    return [f"{PLAN_UNAVAILABLE_MESSAGE}: {report.error}"]


def _group_lines(report: PublishOutcomeReport) -> list[str]:
    """Render the summary header and each non-empty outcome group."""
    if not report.entries:
        return [f"Publish outcome summary ({report.mode}): no publishable crates"]
    header = (
        f"Publish outcome summary ({report.mode}): status={report.status} "
        f"{_format_counts(report.counts)}"
    )
    lines = [header]
    for outcome in _OUTCOME_ORDER:
        entries = [entry for entry in report.entries if entry.outcome is outcome]
        if entries:
            rendered = ", ".join(_format_entry(entry) for entry in entries)
            lines.append(f"{_OUTCOME_HEADINGS[outcome]} ({len(entries)}): {rendered}")
    return lines


def format_summary_lines(report: PublishOutcomeReport) -> list[str]:
    """Render the human-readable summary lines for ``report``.

    Parameters
    ----------
    report : PublishOutcomeReport
        The pure report value to render.

    Returns
    -------
    list[str]
        The header, one line per non-empty outcome group, and any plan-time
        skip lines. A run without a plan renders the plan-unavailable message.
    """
    if not report.plan_available:
        return _plan_unavailable_lines(report)
    return [*_group_lines(report), *_skip_lines(report)]


def _skipped_payload(
    crates: cabc.Iterable[WorkspaceCrate],
    redact: cabc.Callable[[str], str],
) -> list[dict[str, str]]:
    """Render plan-time skipped crates as report entries."""
    return [
        {"crate": redact(crate.name), "version": redact(crate.version)}
        for crate in crates
    ]


def _entry_payload(
    entry: CrateOutcomeEntry, redact: cabc.Callable[[str], str]
) -> dict[str, object]:
    """Render one planned crate's report entry."""
    record = entry.record
    return {
        "crate": redact(record.crate.name),
        "version": redact(record.crate.version),
        "outcome": entry.outcome.value,
        "registry": None if record.registry is None else redact(record.registry),
        "package": record.package.value,
        "publish": record.publish.value,
        "detail": None if record.detail is None else redact(record.detail),
    }


def render_json_payload(
    report: PublishOutcomeReport, *, redact: cabc.Callable[[str], str] = str
) -> dict[str, object]:
    """Render ``report`` as a JSON-ready mapping.

    Parameters
    ----------
    report : PublishOutcomeReport
        The pure report value to render.
    redact : cabc.Callable[[str], str]
        Redact dynamic text while preserving the report schema.

    Returns
    -------
    dict[str, object]
        The versioned report schema, including an empty crate list when no
        plan was available.
    """
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": report.mode,
        "status": report.status,
        "plan_available": report.plan_available,
        "error": None if report.error is None else redact(report.error),
        "crates": [_entry_payload(entry, redact) for entry in report.entries],
        "totals": {outcome.value: report.counts[outcome] for outcome in _OUTCOME_ORDER},
        "skipped_manifest": _skipped_payload(report.skipped_manifest, redact),
        "skipped_configuration": _skipped_payload(report.skipped_configuration, redact),
    }


__all__ = [
    "PLAN_UNAVAILABLE_MESSAGE",
    "PUBLISH_CRATE_METRIC",
    "SCHEMA_VERSION",
    "CrateOutcomeEntry",
    "PublishOutcomeReport",
    "build_report",
    "format_summary_lines",
    "render_json_payload",
]
