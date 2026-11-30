"""Emit one publish run's outcome summary, counters, and JSON report.

This is the command side of publish outcome reporting. The pure report query
and renderers live in :mod:`lading.commands.publish_outcome_report`; this module
sequences them exactly once, records the ``publish.crate`` counter series, and
writes the optional JSON report. Its own failures are logged and suppressed so
they cannot mask the publish result.
"""

import collections.abc as cabc
import dataclasses as dc
import json
import logging
import typing as typ
from pathlib import Path

from lading.commands.publish_outcome_report import (
    PUBLISH_CRATE_METRIC,
    PublishOutcomeReport,
    build_report,
    format_summary_lines,
    render_json_payload,
)
from lading.commands.publish_sccache_report import write_atomically
from lading.utils import metrics

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.commands.publish_outcomes import PublishLedger
    from lading.commands.publish_plan import PublishPlan

LOGGER = logging.getLogger(__name__)

type _CounterSink = cabc.Callable[..., None]
type _ReportWriter = cabc.Callable[[Path, str], None]


@dc.dataclass(slots=True)
class PublishOutcomeFinalizer:
    """Run the summary, counter, and JSON report commands exactly once.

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
    counter_sink : cabc.Callable[..., None]
        Counter recorder, defaulting to
        :func:`lading.utils.metrics.increment_counter`.
    redact : cabc.Callable[[str], str]
        Redaction of error text before it enters the generated report.
    report_writer : cabc.Callable[[Path, str], None]
        Atomic file writer, defaulting to
        :func:`lading.commands.publish_sccache_report.write_atomically`.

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
    counter_sink: _CounterSink = metrics.increment_counter
    report_writer: _ReportWriter = write_atomically
    redact: cabc.Callable[[str], str] = str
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
        a successful run. This is the single exception boundary for reporting;
        :func:`lading.commands.publish.run` calls it directly rather than
        wrapping it a second time.
        """
        if self._emitted:
            return
        self._emitted = True
        try:
            report = build_report(
                plan=self.plan,
                ledger=self.ledger,
                live=self.live,
                error=self.error,
            )
            if report.error is not None:
                report = dc.replace(report, error=self.redact(report.error))
            self._log_summary(report)
            self._record_counters(report)
            if self.summary_json is not None:
                self._write_report(report)
        except Exception:
            LOGGER.warning(
                "Could not summarize publish outcomes; the publish result stands",
                exc_info=True,
            )

    def _log_summary(self, report: PublishOutcomeReport) -> None:
        """Log the summary lines at the run's outcome level."""
        level = logging.INFO if report.status == "succeeded" else logging.ERROR
        for line in format_summary_lines(report):
            LOGGER.log(level, "%s", line)

    def _record_counters(self, report: PublishOutcomeReport) -> None:
        """Record one ``publish.crate`` series value per planned crate."""
        for entry in report.entries:
            self.counter_sink(
                PUBLISH_CRATE_METRIC,
                crate=entry.record.crate.name,
                outcome=entry.outcome.value,
            )

    def _write_report(self, report: PublishOutcomeReport) -> None:
        """Write the JSON report atomically, warning on an I/O failure."""
        path = self.summary_json
        if path is None:  # pragma: no cover - guarded by emit
            return
        content = json.dumps(render_json_payload(report), indent=2, sort_keys=True)
        content += "\n"
        try:
            self.report_writer(path, content)
        except OSError as exc:
            LOGGER.warning("Could not write publish summary to %s: %s", path, exc)
            return
        LOGGER.info("Publish summary written to %s", path)


__all__ = ["PublishOutcomeFinalizer"]
