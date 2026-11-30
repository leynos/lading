"""Tests for the publish outcome JSON report."""

import collections.abc as cabc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_outcome_report
from lading.commands.publish_outcome_report import PublishOutcomeFinalizer
from lading.utils import metrics

from .publish_outcome_report_helpers import summary_case


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def _report_payload(
    tmp_path: Path,
    *,
    live: bool,
    error: BaseException | None = None,
) -> dict[str, object]:
    """Emit a finalizer with a JSON report and parse the written file."""
    plan, ledger = summary_case(live=live)
    path = tmp_path / "report.json"
    PublishOutcomeFinalizer(
        plan=plan,
        ledger=ledger,
        live=live,
        summary_json=path,
        error=error,
    ).emit()
    return typ.cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize(
    ("live", "expected_mode", "alpha_outcome"),
    [
        pytest.param(False, "dry-run", "dry_run_ok", id="dry-run"),
        pytest.param(True, "live", "published", id="live"),
    ],
)
def test_json_report_records_the_schema(
    tmp_path: Path,
    *,
    live: bool,
    expected_mode: str,
    alpha_outcome: str,
) -> None:
    """The report carries the documented fields and per-crate evidence."""
    report = _report_payload(tmp_path, live=live)

    assert report["schema_version"] == publish_outcome_report.SCHEMA_VERSION, (
        "the report schema version must be stable"
    )
    assert report["mode"] == expected_mode, "the report must name the run mode"
    assert report["status"] == "succeeded", "the report must record the status"
    assert report["plan_available"] is True, "a plan existed for this run"
    assert report["error"] is None, "a successful run has no error"
    crates = typ.cast("list[dict[str, object]]", report["crates"])
    assert [entry["crate"] for entry in crates] == [
        "alpha",
        "beta",
        "gamma",
        "delta",
    ], "the report must list every planned crate in plan order"
    assert crates[0]["outcome"] == alpha_outcome, (
        "the first crate must carry its derived outcome"
    )
    assert crates[0]["registry"] is None, "the stub did not report a registry"
    assert crates[0]["package"] == "succeeded", (
        "the package phase result must be recorded"
    )
    assert crates[0]["publish"] == "succeeded", (
        "the publish phase result must be recorded"
    )
    assert crates[2]["outcome"] == "failed", (
        "the failed crate must carry the failed outcome"
    )
    assert crates[2]["detail"] == "cargo publish failed", (
        "the failed crate must carry its detail"
    )
    expected_totals = {
        "published": 1 if live else 0,
        "dry_run_ok": 0 if live else 1,
        "already_published": 1,
        "dry_run_downgraded": 0,
        "failed": 1,
        "not_attempted": 1,
    }
    assert typ.cast("dict[str, int]", report["totals"]) == expected_totals, (
        "the totals must count each outcome"
    )
    assert report["skipped_manifest"] == [
        {"crate": "skipped_manifest", "version": "0.1.0"}
    ], "manifest skips must be recorded separately"
    assert report["skipped_configuration"] == [
        {"crate": "skipped_configuration", "version": "0.1.0"}
    ], "configuration exclusions must be recorded separately"


def test_json_report_records_failure_details(tmp_path: Path) -> None:
    """A failed run records the error and the failed status."""
    report = _report_payload(
        tmp_path, live=False, error=RuntimeError("preflight failed")
    )

    assert report["status"] == "failed", "the report must record the failure"
    assert report["error"] == "preflight failed", (
        "the report must carry the failing error"
    )
    assert report["plan_available"] is True, "a plan existed when the run failed"


def test_json_report_before_planning(tmp_path: Path) -> None:
    """A pre-plan failure writes an empty, explicitly unavailable report."""
    path = tmp_path / "report.json"

    PublishOutcomeFinalizer(
        plan=None,
        ledger=None,
        live=True,
        summary_json=path,
        error=RuntimeError("graph discovery failed"),
    ).emit()

    report = typ.cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))
    assert report["plan_available"] is False, (
        "a pre-plan failure must say no plan was available"
    )
    assert report["crates"] == [], "there are no crates to report"
    assert report["status"] == "failed", "the report must record the failure"
    assert report["mode"] == "live", "the configured mode must be preserved"
    assert report["error"] == "graph discovery failed", (
        "the report must carry the failing error"
    )
    zero_totals = dict.fromkeys(
        (
            "published",
            "dry_run_ok",
            "already_published",
            "dry_run_downgraded",
            "failed",
            "not_attempted",
        ),
        0,
    )
    assert typ.cast("dict[str, int]", report["totals"]) == zero_totals, (
        "no outcome may be invented before planning"
    )


def test_json_write_failure_only_warns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unwritable report must not fail or mask the publish result."""
    caplog.set_level(logging.WARNING, logger=publish_outcome_report.LOGGER.name)
    plan, ledger = summary_case()

    def _refuse(*_args: object, **_kwargs: object) -> None:
        """Fail the atomic write the way a permissions error would."""
        message = "permission denied"
        raise OSError(message)

    monkeypatch.setattr(publish_outcome_report, "write_atomically", _refuse)

    PublishOutcomeFinalizer(
        plan=plan,
        ledger=ledger,
        live=False,
        summary_json=tmp_path / "report.json",
    ).emit()

    assert any(
        "Could not write publish summary" in message for message in caplog.messages
    ), "an unwritable report must be reported as a warning"
