"""Regression tests for subprocess runner invocation logging.

Issue #104: every external command used to be logged twice — once at INFO
by ``subprocess_runner`` and once at DEBUG by ``invoke_via_subprocess``.
These tests pin the single-log contract.
"""

import logging
import typing as typ

from lading.runtime import CaptureControls
from lading.runtime.subprocess_runner import subprocess_runner

if typ.TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from syrupy.assertion import SnapshotAssertion

_RUNNER_LOGGER = "lading.runtime.subprocess_runner"


def _invocation_records(
    caplog: pytest.LogCaptureFixture,
) -> list[logging.LogRecord]:
    """Return records that render the external command line."""
    return [
        record
        for record in caplog.records
        if "Running external command" in record.getMessage()
    ]


def _assert_no_spawn_record(caplog: pytest.LogCaptureFixture) -> None:
    """Assert the removed DEBUG spawn log is absent (regression for #104)."""
    assert all(
        "Spawning subprocess:" not in record.getMessage() for record in caplog.records
    ), "Unexpected 'Spawning subprocess:' log emitted"


def test_inherited_environment_values_are_not_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A copied ``os.environ`` must not leak inherited values into the log."""
    import os

    from lading.runtime import process_env

    monkeypatch.setenv("DATABASE_URL", "postgres://user:secret@host/db")
    caplog.set_level("DEBUG", logger="lading.runtime.process_env")

    process_env.log_subprocess_environment(dict(os.environ))

    assert "secret" not in caplog.text, (
        "an inherited value must not be logged, whatever its key is called"
    )


def test_command_logged_exactly_once(
    caplog: pytest.LogCaptureFixture,
    snapshot: SnapshotAssertion,
) -> None:
    """A command produces a single invocation log record at INFO."""
    caplog.set_level(logging.DEBUG, logger=_RUNNER_LOGGER)

    exit_code, stdout, stderr = subprocess_runner(
        ("echo", "hello"), controls=CaptureControls(echo_stdout=False)
    )

    assert exit_code == 0, "expected exit code 0"
    assert stdout.strip() == "hello", 'expected stdout to contain "hello"'
    assert not stderr, "expected empty stderr"
    records = _invocation_records(caplog)
    assert len(records) == 1, "expected exactly one invocation record"
    assert records[0].levelno == logging.INFO, "expected invocation at INFO level"
    assert records[0].getMessage() == snapshot(), "expected message to match snapshot"
    _assert_no_spawn_record(caplog)


def test_command_logged_exactly_once_with_cwd(
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
    snapshot: SnapshotAssertion,
) -> None:
    """The single invocation record includes the working directory."""
    caplog.set_level(logging.DEBUG, logger=_RUNNER_LOGGER)

    exit_code, _, _ = subprocess_runner(
        ("echo", "hello"),
        cwd=tmp_path,
        controls=CaptureControls(echo_stdout=False),
    )

    assert exit_code == 0, "expected exit code 0"
    records = _invocation_records(caplog)
    assert len(records) == 1, "expected exactly one invocation record"
    assert records[0].levelno == logging.INFO, "expected invocation at INFO level"
    redacted = records[0].getMessage().replace(str(tmp_path), "<tmpdir>")
    assert redacted == snapshot(), "expected redacted cwd message to match snapshot"
    _assert_no_spawn_record(caplog)
