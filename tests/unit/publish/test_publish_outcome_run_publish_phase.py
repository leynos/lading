"""Run-level tests for publish-phase failures and interruptions."""

import collections.abc as cabc
import json
import logging
from pathlib import Path

import pytest

from lading.commands.publish_errors import PublishError
from lading.utils import metrics

from .publish_outcome_run_helpers import (
    HEADER_LIVE_PARTIAL,
    CargoScript,
    RunOptions,
    assert_counter,
    cargo_runner,
    run_publish,
    summary_messages,
)


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def test_live_publish_failure_reports_outcome_and_json(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A live publish-phase failure is classified and written to JSON."""
    caplog.set_level(logging.INFO)
    report = tmp_path / "summary.json"

    with pytest.raises(PublishError):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(fail_publish=frozenset({"beta"}))),
            live=True,
            options=RunOptions(summary_json=report),
        )

    assert summary_messages(caplog) == [
        HEADER_LIVE_PARTIAL,
        "Published (1): alpha@0.1.0",
        (
            "Failed (1): beta@0.1.0 (registry unknown): cargo publish failed "
            "for crate beta@0.1.0 (registry unknown) with exit code 1: "
            "publish failed"
        ),
        "Not attempted (1): gamma@0.1.0",
    ], "a publish-phase failure must not be reported as a package failure"
    assert_counter("alpha", "published")
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert {entry["crate"]: entry["outcome"] for entry in payload["crates"]} == {
        "alpha": "published",
        "beta": "failed",
        "gamma": "not_attempted",
    }, "the JSON report must record the publish-phase outcomes"


def test_live_publish_interrupt_records_interrupted_detail_and_json(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A live publish-phase interruption is reported without a guessed registry."""
    caplog.set_level(logging.INFO)
    report = tmp_path / "summary.json"

    with pytest.raises(KeyboardInterrupt):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(interrupt_publish=frozenset({"beta"}))),
            live=True,
            options=RunOptions(summary_json=report),
        )

    assert any(
        "Failed (1): beta@0.1.0 (registry unknown): "
        "interrupted; registry state unknown" in message
        for message in caplog.messages
    ), "a publish-phase interruption must use the interrupted detail"
    assert_counter("alpha", "published")
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")
    payload = json.loads(report.read_text(encoding="utf-8"))
    beta = next(entry for entry in payload["crates"] if entry["crate"] == "beta")
    assert beta["outcome"] == "failed", (
        "the interrupted crate must be reported as failed"
    )
    assert beta["detail"] == "interrupted; registry state unknown", (
        "the interrupted detail must reach the JSON report"
    )
