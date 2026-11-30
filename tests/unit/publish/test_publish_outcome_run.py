"""Run-level tests for publish outcome reporting (issue #380)."""

import collections.abc as cabc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands.publish_errors import PublishPreflightError
from lading.utils import metrics

from .publish_outcome_run_helpers import (
    COMPLETED_PREFIX,
    HEADER_DRY_RUN_DOWNGRADE,
    HEADER_DRY_RUN_PACKAGE_FAILURE,
    HEADER_DRY_RUN_SUCCESS,
    HEADER_LIVE_PARTIAL,
    HEADER_LIVE_SUCCESS,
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


def test_live_success_reports_published_crates_and_registry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A live run names each published crate and the observed registry."""
    caplog.set_level(logging.INFO)

    summary = run_publish(tmp_path, runner=cargo_runner(CargoScript()), live=True)

    assert summary.startswith("Publish plan for"), (
        "the returned plan string must keep its existing shape"
    )
    assert summary_messages(caplog) == [
        HEADER_LIVE_SUCCESS,
        "Published (3): alpha@0.1.0, beta@0.1.0, gamma@0.1.0",
    ], "the live summary must report every published crate"
    assert any(
        "Successfully published crate alpha@0.1.0 to registry crates-io "
        "(1/3)" in message
        for message in caplog.messages
    ), "the live success line must carry name@version and the observed registry"
    for crate in ("alpha", "beta", "gamma"):
        assert_counter(crate, "published")
    summary_index = caplog.messages.index(summary_messages(caplog)[0])
    completion_index = caplog.messages.index(
        next(
            message
            for message in caplog.messages
            if message.startswith(COMPLETED_PREFIX)
        )
    )
    assert summary_index < completion_index, (
        "the summary must be logged before the completion line"
    )


_FAILED_BETA_DETAIL = (
    "Failed (1): beta@0.1.0 (registry unknown): cargo package failed "
    "for crate beta@0.1.0 (registry unknown) with exit code 1: "
    "packaging failed"
)


class _PackageFailureCase(typ.NamedTuple):
    """One package failure and the summary it must produce."""

    live: bool
    header: str
    groups: tuple[str, ...]
    alpha_outcome: str


_PACKAGE_FAILURE_CASES = (
    pytest.param(
        _PackageFailureCase(
            live=True,
            header=HEADER_LIVE_PARTIAL,
            groups=(
                "Published (1): alpha@0.1.0",
                _FAILED_BETA_DETAIL,
                "Not attempted (1): gamma@0.1.0",
            ),
            alpha_outcome="published",
        ),
        id="live",
    ),
    pytest.param(
        _PackageFailureCase(
            live=False,
            header=HEADER_DRY_RUN_PACKAGE_FAILURE,
            groups=(
                _FAILED_BETA_DETAIL,
                "Not attempted (2): alpha@0.1.0, gamma@0.1.0",
            ),
            alpha_outcome="not_attempted",
        ),
        id="dry-run",
    ),
)


@pytest.mark.parametrize("case", _PACKAGE_FAILURE_CASES)
def test_package_failure_accounts_for_earlier_and_later_crates(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: _PackageFailureCase
) -> None:
    """A failing crate leaves earlier work and later crates accounted for."""
    caplog.set_level(logging.INFO)

    with pytest.raises(PublishPreflightError):
        run_publish(
            tmp_path,
            runner=cargo_runner(CargoScript(fail_package=frozenset({"beta"}))),
            live=case.live,
        )

    assert summary_messages(caplog) == [
        case.header,
        *case.groups,
    ], "the failed run must account for earlier and later crates"
    assert_counter("alpha", case.alpha_outcome)
    assert_counter("beta", "failed")
    assert_counter("gamma", "not_attempted")


def test_live_already_published_is_skipped_and_counted(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An already-published version is reported as a skip, not a failure."""
    caplog.set_level(logging.INFO)

    run_publish(
        tmp_path,
        runner=cargo_runner(CargoScript(already_published=frozenset({"beta"}))),
        live=True,
    )

    assert "Already published (1): beta@0.1.0" in caplog.messages, (
        "the summary must report the already-published crate"
    )
    assert any(
        message == "Crate beta@0.1.0 is already published at registry unknown; skipping"
        for message in caplog.messages
    ), "the skip line must carry name@version and an explicit unknown registry"
    assert_counter("beta", "already_published")


def test_dry_run_downgrade_is_reported_as_dry_run_downgraded(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A tolerated index miss gets its own outcome, not a failure."""
    caplog.set_level(logging.INFO)

    run_publish(
        tmp_path,
        runner=cargo_runner(CargoScript(index_miss_package=frozenset({"beta"}))),
        live=False,
        options=RunOptions(allow_unpublished_workspace_deps=True),
    )

    assert summary_messages(caplog) == [
        HEADER_DRY_RUN_DOWNGRADE,
        "Dry-run OK (2): alpha@0.1.0, gamma@0.1.0",
        "Dry-run downgraded (1): beta@0.1.0",
    ], "the downgrade must be reported as its own outcome"
    assert_counter("beta", "dry_run_downgraded")


def test_dry_run_success_names_the_dry_run_outcome(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A successful dry run uses ``dry_run_ok`` and an unknown registry."""
    caplog.set_level(logging.INFO)

    run_publish(tmp_path, runner=cargo_runner(CargoScript()), live=False)

    assert summary_messages(caplog) == [
        HEADER_DRY_RUN_SUCCESS,
        "Dry-run OK (3): alpha@0.1.0, beta@0.1.0, gamma@0.1.0",
    ], "a successful dry run must report dry_run_ok"
    assert any(
        message.startswith("Dry-run publish succeeded for crate alpha@0.1.0 (1/3) in ")
        and message.endswith("; registry unknown")
        for message in caplog.messages
    ), "dry-run success must not imply a registry it never observed"


def test_live_success_reports_each_crates_observed_registry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Every published crate reports the non-default registry Cargo observed."""
    caplog.set_level(logging.INFO)
    report = tmp_path / "summary.json"

    run_publish(
        tmp_path,
        runner=cargo_runner(CargoScript(), registry="internal"),
        live=True,
        options=RunOptions(summary_json=report),
    )

    for crate in ("alpha", "beta", "gamma"):
        assert any(
            f"Successfully published crate {crate}@0.1.0 to registry internal "
            in message
            for message in caplog.messages
        ), f"{crate} must report the registry Cargo observed"
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert {entry["crate"]: entry["registry"] for entry in payload["crates"]} == {
        "alpha": "internal",
        "beta": "internal",
        "gamma": "internal",
    }, "the JSON report must carry the observed registry for every crate"
