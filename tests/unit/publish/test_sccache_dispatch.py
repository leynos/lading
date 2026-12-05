"""Pipeline integration tests for the sccache instrumentation (issue #252).

With ``sccache_stats`` on, ``_dispatch_publication`` queries the wrapper
before the first cargo build and after every per-crate cargo invocation, in
both the dry-run and live pipelines, logs one summary line per invocation,
writes the report even when a crate fails, and never queries when the flag is
off or no wrapper is configured.
"""

import collections.abc as cabc
import dataclasses as dc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_pipeline, publish_plan, publish_staging
from lading.commands.publish_errors import PublishPreflightError
from lading.utils import metrics

from .sccache_doubles import (
    JSON_QUERY,
    PIPELINE_LOGGER,
    TEXT_QUERY,
    WRAPPER,
    ScriptedRunner,
    payload,
)

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from lading.runtime import CaptureControls


@pytest.fixture(autouse=True)
def _metrics_registry() -> cabc.Iterator[None]:
    """Reset the in-process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def _cargo_calls(calls: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
    """Return only the cargo invocations from a recorded call list."""
    return [call for call in calls if call[0] == "cargo"]


def _label(call: tuple[str, ...]) -> str:
    """Name a recorded call as ``sccache:json``, ``sccache:text``, or cargo."""
    if call == JSON_QUERY:
        return "sccache:json"
    if call == TEXT_QUERY:
        return "sccache:text"
    return f"{call[0]}:{call[1]}"


def _expected_sequence(*, live: bool, crate_count: int) -> list[str]:
    """Return the query/cargo call order the dispatch layer must produce."""
    if live:
        per_crate = ["cargo:package", "sccache:json", "cargo:publish", "sccache:json"]
        builds = per_crate * crate_count
    else:
        builds = ["cargo:package", "sccache:json"] * crate_count + [
            "cargo:publish",
            "sccache:json",
        ] * crate_count
    return ["sccache:json", *builds, "sccache:text"]


@dc.dataclass(frozen=True, slots=True)
class _DispatchRun:
    """Outcome of one instrumented ``_dispatch_publication`` call."""

    plan: publish_plan.PublishPlan
    runner: ScriptedRunner
    report: Path


def _run_instrumented_dispatch(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    tmp_path: Path,
    *,
    live: bool,
) -> _DispatchRun:
    """Dispatch the pipeline with statistics on and a wrapper configured."""
    plan, preparation, _staging_root = publish_plan_and_prep
    payloads = [payload(10 * step, 8 * step, 2 * step) for step in range(1, 9)]
    runner = ScriptedRunner(payloads)
    report = tmp_path / "sccache-report.json"
    options = publish_pipeline._PublishExecutionOptions(
        live=live, allow_dirty=True, sccache_stats=True, sccache_stats_json=report
    )
    publish_pipeline._dispatch_publication(
        publish_pipeline._DispatchRequest(
            plan=plan,
            preparation=preparation,
            options=options,
            runner=runner,
        )
    )
    return _DispatchRun(plan=plan, runner=runner, report=report)


@pytest.mark.parametrize("live", [False, True], ids=["dry-run", "live"])
def test_dispatch_brackets_every_cargo_invocation_with_a_query(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    live: bool,
) -> None:
    """The baseline precedes the first build; a query follows each invocation."""
    monkeypatch.setenv("RUSTC_WRAPPER", str(WRAPPER))

    run = _run_instrumented_dispatch(publish_plan_and_prep, tmp_path, live=live)

    assert [_label(call) for call in run.runner.calls] == _expected_sequence(
        live=live, crate_count=len(run.plan.publishable)
    ), "a query must bracket every cargo invocation in both pipeline modes"


# The summary line and the report are two separate observable surfaces, so the
# log contract and the report contract are asserted by their own test. The
# dry-run pipeline suffices for both: invocation order per mode is the ordering
# test's concern, and the summary and report logic is shared.
def test_dispatch_logs_one_summary_per_invocation(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every cargo invocation gets one rendered summary line."""
    caplog.set_level(logging.INFO, logger=PIPELINE_LOGGER)
    monkeypatch.setenv("RUSTC_WRAPPER", str(WRAPPER))

    run = _run_instrumented_dispatch(publish_plan_and_prep, tmp_path, live=False)

    cargo_calls = _cargo_calls(run.runner.calls)
    summary_lines = [
        message
        for message in caplog.messages
        if message.startswith("Compiler cache for")
    ]
    assert len(summary_lines) == len(cargo_calls) == 2 * len(run.plan.publishable), (
        "one summary line and one cargo call per crate phase"
    )
    assert all(
        line.endswith("0.0s, requests=10 hits=8 misses=2 errors=0")
        for line in summary_lines
    ), summary_lines


def test_dispatch_report_records_each_invocation(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    snapshot: SnapshotAssertion,
) -> None:
    """Each report entry pairs a crate with the subcommand it was measured for."""
    monkeypatch.setenv("RUSTC_WRAPPER", str(WRAPPER))

    run = _run_instrumented_dispatch(publish_plan_and_prep, tmp_path, live=False)

    cargo_calls = _cargo_calls(run.runner.calls)
    written = json.loads(run.report.read_text(encoding="utf-8"))
    assert [
        (record["subcommand"], record["crate"]) for record in written["crates"]
    ] == [
        (call[1], record["crate"])
        for call, record in zip(cargo_calls, written["crates"], strict=True)
    ], "each report entry must pair the crate with the subcommand it was measured for"
    assert written["delta"] == snapshot(name="delta"), (
        "the pipeline delta must sum the six per-invocation deltas"
    )


def test_dispatch_without_wrapper_warns_and_still_publishes(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A missing wrapper never blocks the dry run."""
    caplog.set_level(logging.WARNING, logger=PIPELINE_LOGGER)
    monkeypatch.delenv("RUSTC_WRAPPER", raising=False)
    plan, preparation, _staging_root = publish_plan_and_prep
    runner = ScriptedRunner([])
    options = publish_pipeline._PublishExecutionOptions(
        live=False, allow_dirty=True, sccache_stats=True
    )

    publish_pipeline._dispatch_publication(
        publish_pipeline._DispatchRequest(
            plan=plan,
            preparation=preparation,
            options=options,
            runner=runner,
        )
    )

    assert all(call[0] == "cargo" for call in runner.calls), (
        "no sccache query may run without a wrapper"
    )
    assert len(_cargo_calls(runner.calls)) == 2 * len(plan.publishable), (
        "the dry run must still package and publish every crate"
    )
    assert len(caplog.messages) == 1, (
        "a missing wrapper must warn exactly once and never abort the dry run"
    )
    assert "does not name an sccache binary" in caplog.messages[0], (
        "the warning must explain that RUSTC_WRAPPER is not an sccache binary"
    )


def test_dispatch_reports_what_it_measured_when_a_crate_fails(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    snapshot: SnapshotAssertion,
) -> None:
    """A failing crate aborts the publish but the report still lands."""
    monkeypatch.setenv("RUSTC_WRAPPER", str(WRAPPER))
    plan, preparation, _staging_root = publish_plan_and_prep
    runner = ScriptedRunner([
        payload(10, 8, 2),
        payload(20, 16, 4),
        payload(30, 24, 6),
    ])
    original_call = runner.__call__

    def _failing_second_package(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Run the script; fail a package command that is the second cargo call."""
        exit_code, stdout, stderr = original_call(
            command, cwd=cwd, env=env, controls=controls
        )
        is_package = tuple(command[:2]) == ("cargo", "package")
        if is_package and len(_cargo_calls(runner.calls)) == 2:
            return 1, "", "error: verify build failed"
        return exit_code, stdout, stderr

    report = tmp_path / "sccache-report.json"
    options = publish_pipeline._PublishExecutionOptions(
        live=False, allow_dirty=True, sccache_stats=True, sccache_stats_json=report
    )

    with pytest.raises(PublishPreflightError):
        publish_pipeline._dispatch_publication(
            publish_pipeline._DispatchRequest(
                plan=plan,
                preparation=preparation,
                options=options,
                runner=_failing_second_package,
            )
        )

    written = json.loads(report.read_text(encoding="utf-8"))
    assert [record["crate"] for record in written["crates"]] == ["alpha", "beta"], (
        "the report must record the crates measured before the failure"
    )
    counters = {
        record["crate"]: {
            key: record[key] for key in ("requests", "hits", "misses", "errors")
        }
        for record in written["crates"]
    }
    assert counters == snapshot(name="crate_counters"), (
        "each crate's counters must be recorded as measured"
    )
    assert runner.calls[-1] == TEXT_QUERY, (
        "the final summary query must be the human-readable text form"
    )


def test_dispatch_without_flag_never_queries(
    publish_plan_and_prep: tuple[
        publish_plan.PublishPlan, publish_staging.PublishPreparation, Path
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the flag off a configured wrapper is left alone."""
    monkeypatch.setenv("RUSTC_WRAPPER", str(WRAPPER))
    plan, preparation, _staging_root = publish_plan_and_prep
    runner = ScriptedRunner([])

    publish_pipeline._dispatch_publication(
        publish_pipeline._DispatchRequest(
            plan=plan,
            preparation=preparation,
            options=publish_pipeline._PublishExecutionOptions(
                live=False, allow_dirty=True
            ),
            runner=runner,
        )
    )

    assert all(call[0] == "cargo" for call in runner.calls), (
        "a configured wrapper is left alone when the flag is off"
    )
