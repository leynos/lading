"""Checked fixture commands preserve success output and report child failures."""

import pytest
from cuprum import CapturedResult

from tests.helpers import test_commands


def test_checked_setup_returns_the_native_capture() -> None:
    """Successful setup leaves captured output available to the fixture."""
    command = test_commands.python_command("-c", "print('ready')")
    result = test_commands.run_checked(command)
    assert isinstance(result, CapturedResult), "fixture lost the native result"
    assert result.ok, result.stderr
    assert result.stdout == "ready\n", "setup output was lost"


def test_checked_setup_reports_the_command_exit_and_diagnostic() -> None:
    """A failed setup identifies the invocation and prefers stderr over stdout."""
    command = test_commands.python_command(
        "-c",
        "import sys; print('progress'); print('boom', file=sys.stderr); sys.exit(3)",
    )
    with pytest.raises(RuntimeError, match="exit code 3") as failure:
        test_commands.run_checked(command)
    message = str(failure.value)
    assert repr(" ".join(command)) in message, "missing failed command"
    assert message.endswith("\nboom"), "expected the child's stderr diagnostic"
