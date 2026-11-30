"""Report one publish run's per-crate outcomes.

The :class:`~lading.commands.publish_outcomes.PublishLedger` holds the
evidence; this module turns it into the operator-facing end-of-run summary, the
``publish.crate`` counter series, and an optional JSON report for release
automation. Reporting observes the run: it never changes a Cargo invocation and
its own failures are logged and suppressed so they cannot mask the publish
outcome.

The run finalizer is owned by :func:`lading.commands.publish.run`. It runs in a
``finally`` block after staging cleanup, so a failed run still gets a summary.
SIGTERM and hard termination cannot produce one, and a CLI workspace-discovery
failure happens before ``run`` is entered.
"""

import collections
import collections.abc as cabc
import dataclasses as dc
import json
import logging
import typing as typ
from pathlib import Path

from lading.commands.publish_outcomes import (
    CrateOutcome,
    PublishLedger,
    crate_label,
    registry_label,
)
from lading.commands.publish_sccache_report import write_atomically
from lading.utils import metrics

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.commands.publish_outcomes import CrateRecord
    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)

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


def _mode(*, live: bool) -> str:
    """Return the report's mode label."""
    return "live" if live else "dry-run"


def _outcome_counts(
    outcomes: cabc.Iterable[CrateOutcome],
) -> dict[CrateOutcome, int]:
    """Count outcomes by category, including zero categories."""
    counts = dict.fromkeys(_OUTCOME_ORDER, 0)
    counts.update(collections.Counter(outcomes))
    return counts


def _format_counts(counts: cabc.Mapping[CrateOutcome, int]) -> str:
    """Render the header's stable ``outcome=count`` sequence."""
    return " ".join(f"{outcome.value}={counts[outcome]}" for outcome in _OUTCOME_ORDER)


def _crate_entries(ledger: PublishLedger, outcome: CrateOutcome) -> list[str]:
    """Render every record that reached ``outcome``."""
    outcomes = ledger.final_outcomes()
    return [
        _format_crate_entry(record, outcome)
        for record, record_outcome in zip(ledger.records, outcomes, strict=True)
        if record_outcome is outcome
    ]


def _format_crate_entry(record: CrateRecord, outcome: CrateOutcome) -> str:
    """Render one crate in a summary group."""
    label = crate_label(record.crate)
    if outcome is not CrateOutcome.FAILED:
        return label
    detail = f": {record.detail}" if record.detail is not None else ""
    return f"{label} ({registry_label(record.registry)}){detail}"


def _skipped_labels(crates: cabc.Iterable[WorkspaceCrate]) -> list[str]:
    """Render plan-time skipped crates as ``name@version`` labels."""
    return [crate_label(crate) for crate in crates]


def _skipped_payload(
    crates: cabc.Iterable[WorkspaceCrate],
) -> list[dict[str, str]]:
    """Render plan-time skipped crates as report entries."""
    return [{"crate": crate.name, "version": crate.version} for crate in crates]


@dc.dataclass(slots=True)
class PublishOutcomeFinalizer:
    """Emit a run summary, counter series, and optional JSON report once.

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
    summary_json : Path | None
        Optional JSON report destination, already resolved against the
        workspace root.
    error : BaseException | None
        The exception that ended the run, or :data:`None` on success.

    Examples
    --------
    >>> finalizer = PublishOutcomeFinalizer(
    ...     plan=None, ledger=None, live=False, error=RuntimeError("preflight")
    ... )
    >>> finalizer.status
    'failed'
    """

    plan: PublishPlan | None
    ledger: PublishLedger | None
    live: bool
    summary_json: Path | None = None
    error: BaseException | None = None
    _emitted: bool = dc.field(default=False, init=False)

    @property
    def status(self) -> str:
        """The run status: ``succeeded`` on success, otherwise ``failed``."""
        return "succeeded" if self.error is None else "failed"

    @property
    def live_mode(self) -> bool:
        """Whether the run publishes for real rather than dry-running."""
        return self.live if self.ledger is None else self.ledger.live

    def emit(self) -> None:
        """Log the summary, record counters, and write the report once.

        Never raises: a reporting failure is logged as a warning and
        suppressed so it cannot replace an in-flight publish exception or fail
        a successful run.
        """
        if self._emitted:
            return
        self._emitted = True
        try:
            self._emit_summary()
            if self.summary_json is not None:
                self._write_report()
        except Exception:
            LOGGER.warning(
                "Could not summarize publish outcomes; the publish result stands",
                exc_info=True,
            )

    def _emit_summary(self) -> None:
        """Log the human-readable summary at the run's outcome level."""
        level = logging.INFO if self.error is None else logging.ERROR
        mode = _mode(live=self.live_mode)
        if self.plan is None or self.ledger is None:
            self._log_plan_unavailable(level)
            return
        if not self.plan.publishable:
            LOGGER.log(
                level,
                "Publish outcome summary (%s): no publishable crates",
                mode,
            )
            self._log_skips()
            return
        outcomes = self.ledger.final_outcomes()
        counts = _outcome_counts(outcomes)
        LOGGER.log(
            level,
            "Publish outcome summary (%s): status=%s %s",
            mode,
            self.status,
            _format_counts(counts),
        )
        for outcome in _OUTCOME_ORDER:
            entries = _crate_entries(self.ledger, outcome)
            if entries:
                LOGGER.log(
                    level,
                    "%s (%d): %s",
                    _OUTCOME_HEADINGS[outcome],
                    len(entries),
                    ", ".join(entries),
                )
        self._log_skips()
        self._increment_counters(outcomes)

    def _log_plan_unavailable(self, level: int) -> None:
        """Explain that no plan was reached, preserving the failing error."""
        if self.error is None:
            LOGGER.log(level, PLAN_UNAVAILABLE_MESSAGE)
            return
        LOGGER.log(level, "%s: %s", PLAN_UNAVAILABLE_MESSAGE, self.error)

    def _log_skips(self) -> None:
        """Report plan-time skips separately from per-crate outcomes."""
        plan = self.plan
        if plan is None:
            return
        for heading, crates in (
            ("Skipped (publish = false)", plan.skipped_manifest),
            ("Skipped via publish.exclude", plan.skipped_configuration),
        ):
            labels = _skipped_labels(crates)
            if labels:
                LOGGER.info("%s (%d): %s", heading, len(labels), ", ".join(labels))

    def _increment_counters(self, outcomes: cabc.Sequence[CrateOutcome]) -> None:
        """Record one ``publish.crate`` series value per planned crate."""
        ledger = self.ledger
        if ledger is None:
            return
        for record, outcome in zip(ledger.records, outcomes, strict=True):
            metrics.increment_counter(
                PUBLISH_CRATE_METRIC,
                crate=record.crate.name,
                outcome=outcome.value,
            )

    def _report_payload(self) -> dict[str, object]:
        """Build the JSON-ready report for this run."""
        plan = self.plan
        ledger = self.ledger
        payload: dict[str, object] = {
            "schema_version": SCHEMA_VERSION,
            "mode": _mode(live=self.live_mode),
            "status": self.status,
            "plan_available": plan is not None and ledger is not None,
            "error": None if self.error is None else str(self.error),
            "crates": [],
            "totals": dict.fromkeys((outcome.value for outcome in _OUTCOME_ORDER), 0),
            "skipped_manifest": [],
            "skipped_configuration": [],
        }
        if plan is None or ledger is None:
            return payload
        outcomes = ledger.final_outcomes()
        counts = _outcome_counts(outcomes)
        payload["crates"] = list(
            map(self._crate_payload, ledger.records, outcomes, strict=True)
        )
        payload["totals"] = {
            outcome.value: counts[outcome] for outcome in _OUTCOME_ORDER
        }
        payload["skipped_manifest"] = _skipped_payload(plan.skipped_manifest)
        payload["skipped_configuration"] = _skipped_payload(plan.skipped_configuration)
        return payload

    @staticmethod
    def _crate_payload(record: CrateRecord, outcome: CrateOutcome) -> dict[str, object]:
        """Render one planned crate's report entry."""
        return {
            "crate": record.crate.name,
            "version": record.crate.version,
            "outcome": outcome.value,
            "registry": record.registry,
            "package": record.package.value,
            "publish": record.publish.value,
            "detail": record.detail,
        }

    def _write_report(self) -> None:
        """Write the JSON report atomically, warning on an I/O failure."""
        path = self.summary_json
        if path is None:  # pragma: no cover - guarded by emit
            return
        content = json.dumps(self._report_payload(), indent=2, sort_keys=True) + "\n"
        try:
            write_atomically(path, content)
        except OSError as exc:
            LOGGER.warning("Could not write publish summary to %s: %s", path, exc)
            return
        LOGGER.info("Publish summary written to %s", path)


__all__ = [
    "PLAN_UNAVAILABLE_MESSAGE",
    "PUBLISH_CRATE_METRIC",
    "SCHEMA_VERSION",
    "PublishOutcomeFinalizer",
]
