"""Tests for the run-level publish outcome summary."""

import collections.abc as cabc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import (
    publish_outcome_finalizer,
    publish_outcome_report,
    publish_outcomes,
)
from lading.commands.publish_outcome_finalizer import PublishOutcomeFinalizer
from lading.commands.publish_outcome_report import (
    PLAN_UNAVAILABLE_MESSAGE,
    PUBLISH_CRATE_METRIC,
)
from lading.commands.publish_outcomes import PhaseResult
from lading.utils import metrics

from .publish_outcome_report_helpers import (
    ledger_with_outcomes,
    make_crate,
    make_plan,
    summary_case,
)

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def test_summary_lists_each_outcome_group_and_skips(
    caplog: pytest.LogCaptureFixture, snapshot: SnapshotAssertion
) -> None:
    """The summary reports counts, crate labels, details, and plan skips."""
    caplog.set_level(logging.INFO, logger=publish_outcome_finalizer.LOGGER.name)
    plan, ledger = summary_case()

    PublishOutcomeFinalizer(plan=plan, ledger=ledger, live=False).emit()

    assert tuple(caplog.messages) == snapshot(), (
        "the summary lines are an operator contract"
    )


def test_summary_uses_error_level_on_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed run emits its summary at ERROR with status=failed."""
    caplog.set_level(logging.ERROR, logger=publish_outcome_finalizer.LOGGER.name)
    plan, ledger = summary_case()

    PublishOutcomeFinalizer(
        plan=plan, ledger=ledger, live=False, error=RuntimeError("boom")
    ).emit()

    assert caplog.records[0].levelno == logging.ERROR, (
        "a failed run must not hide its summary at INFO"
    )
    assert "status=failed" in caplog.records[0].getMessage(), (
        "the header must report the failed status"
    )


def test_summary_records_one_counter_per_planned_crate(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every planned crate gets one counter series; skipped crates get none."""
    caplog.set_level(logging.INFO, logger=publish_outcome_finalizer.LOGGER.name)
    plan, ledger = summary_case()

    PublishOutcomeFinalizer(plan=plan, ledger=ledger, live=False).emit()

    expected = {
        "alpha": "dry_run_ok",
        "beta": "already_published",
        "gamma": "failed",
        "delta": "not_attempted",
    }
    for crate, outcome in expected.items():
        assert (
            metrics.counter_value(PUBLISH_CRATE_METRIC, crate=crate, outcome=outcome)
            == 1
        ), f"{crate} must have exactly one {outcome} counter"
    assert (
        metrics.counter_value(
            PUBLISH_CRATE_METRIC, crate="skipped_manifest", outcome="not_attempted"
        )
        == 0
    ), "manifest skips are not planned crates"
    assert (
        metrics.counter_value(
            PUBLISH_CRATE_METRIC, crate="skipped_configuration", outcome="not_attempted"
        )
        == 0
    ), "configuration exclusions are not planned crates"


def test_emit_is_idempotent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A second emit call must not duplicate logs or counters."""
    caplog.set_level(logging.INFO, logger=publish_outcome_finalizer.LOGGER.name)
    plan, ledger = summary_case()
    finalizer = PublishOutcomeFinalizer(plan=plan, ledger=ledger, live=False)

    finalizer.emit()
    finalizer.emit()

    summaries = [
        message
        for message in caplog.messages
        if message.startswith("Publish outcome summary")
    ]
    assert len(summaries) == 1, "the summary must be emitted exactly once"
    assert (
        metrics.counter_value(PUBLISH_CRATE_METRIC, crate="alpha", outcome="dry_run_ok")
        == 1
    ), "repeated finalization must not double count"


def test_empty_plan_reports_no_publishable_crates(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An empty plan reports that fact and records no counters."""
    caplog.set_level(logging.INFO, logger=publish_outcome_finalizer.LOGGER.name)
    plan = make_plan([], skipped_manifest=[make_crate("skipped")])
    ledger = publish_outcomes.PublishLedger(live=False, crates=[])

    PublishOutcomeFinalizer(plan=plan, ledger=ledger, live=False).emit()

    assert (
        "Publish outcome summary (dry-run): no publishable crates" in caplog.messages
    ), "an empty plan must say so rather than print zeroed groups"
    assert "Skipped (publish = false) (1): skipped@0.1.0" in caplog.messages, (
        "an empty plan must still explain which crates were skipped"
    )
    assert not metrics.snapshot(), "an empty plan must record no counters"


def test_plan_unavailable_reports_the_failing_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pre-plan failure names the error and records no counters."""
    caplog.set_level(logging.ERROR, logger=publish_outcome_finalizer.LOGGER.name)

    PublishOutcomeFinalizer(
        plan=None, ledger=None, live=False, error=RuntimeError("preflight failed")
    ).emit()

    assert caplog.messages == [f"{PLAN_UNAVAILABLE_MESSAGE}: preflight failed"], (
        "a failure before planning must be explained with its error"
    )
    assert not metrics.snapshot(), "there are no planned crates to count"


def test_summary_reports_a_downgraded_dry_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A tolerated index miss gets its own dry-run outcome."""
    caplog.set_level(logging.INFO, logger=publish_outcome_finalizer.LOGGER.name)
    crate = make_crate("alpha")
    plan = make_plan([crate])
    ledger = ledger_with_outcomes(
        plan,
        [(PhaseResult.DOWNGRADED, PhaseResult.SUCCEEDED)],
    )

    PublishOutcomeFinalizer(plan=plan, ledger=ledger, live=False).emit()

    assert "Dry-run downgraded (1): alpha@0.1.0" in caplog.messages, (
        "the downgraded group must be listed"
    )
    assert (
        metrics.counter_value(
            PUBLISH_CRATE_METRIC, crate="alpha", outcome="dry_run_downgraded"
        )
        == 1
    ), "the downgraded crate must get one counter"


def test_build_report_is_idempotent_and_pure(tmp_path: Path) -> None:
    """The report query returns equal values and performs no side effects."""
    plan, ledger = summary_case()
    unrelated = tmp_path / "report.json"

    first = publish_outcome_report.build_report(
        plan=plan, ledger=ledger, live=False, error=None
    )
    second = publish_outcome_report.build_report(
        plan=plan, ledger=ledger, live=False, error=None
    )

    assert first == second, "the pure query must be idempotent"
    assert not metrics.snapshot(), "the query must record no counters"
    assert not unrelated.exists(), "the query must write no file"


def test_finalizer_uses_injected_sinks(tmp_path: Path) -> None:
    """Counters and the report write go through the injected sinks."""
    plan, ledger = summary_case()
    path = tmp_path / "report.json"
    counter_calls: list[tuple[str, dict[str, str]]] = []
    writer_calls: list[tuple[Path, str]] = []

    def _counter(name: str, **labels: str) -> None:
        """Record one counter call."""
        counter_calls.append((name, labels))

    def _writer(destination: Path, content: str) -> None:
        """Record one report write."""
        writer_calls.append((destination, content))

    PublishOutcomeFinalizer(
        plan=plan,
        ledger=ledger,
        live=False,
        summary_json=path,
        counter_sink=_counter,
        report_writer=_writer,
    ).emit()

    assert len(counter_calls) == len(plan.publishable), (
        "one counter must be recorded per planned crate"
    )
    assert {name for name, _labels in counter_calls} == {
        publish_outcome_report.PUBLISH_CRATE_METRIC
    }, "every counter call must use the publish.crate metric"
    assert not metrics.snapshot(), "the injected sink must replace the global registry"
    assert len(writer_calls) == 1, "the report must be written exactly once"
    destination, content = writer_calls[0]
    assert destination == path, "the writer must receive the configured path"
    payload = json.loads(content)
    assert payload["schema_version"] == publish_outcome_report.SCHEMA_VERSION, (
        "the written report must use the versioned schema"
    )
