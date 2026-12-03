"""Tests for the subprocess runner's stream and deadline controls.

The release-provenance probe needs both: a remote that stalls must not hold a
release open, and a Git diagnostic that may carry credentials must not be
mirrored before it can be sanitized.
"""

import importlib
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from lading.runtime import (
    CaptureControls,
    CommandTimeoutError,
    SubprocessContext,
    subprocess_runner,
)
from lading.runtime.subprocess_runner import invoke_via_subprocess

_SHELL = shutil.which("sh") or "/bin/sh"
_WRITE_STDERR = (
    "import sys; sys.stderr.write('secret-bearing detail'); sys.stderr.flush()"
)


def test_echo_stderr_mirrors_the_captured_text(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """By default stderr is mirrored as well as captured."""
    exit_code, stdout, stderr = subprocess_runner((sys.executable, "-c", _WRITE_STDERR))

    assert exit_code == 0, "the probe command must succeed"
    assert not stdout, "the command writes nothing to stdout"
    assert stderr == "secret-bearing detail", "the text must be captured"
    assert "secret-bearing detail" in capsys.readouterr().err, (
        "stderr must be mirrored by default"
    )


def test_echo_stderr_false_captures_without_mirroring(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A caller that must sanitize first suppresses the mirror and keeps the text."""
    exit_code, _stdout, stderr = subprocess_runner(
        (sys.executable, "-c", _WRITE_STDERR),
        controls=CaptureControls(echo_stderr=False),
    )

    assert exit_code == 0, "the probe command must succeed"
    assert stderr == "secret-bearing detail", "the text must still be captured"
    assert "secret-bearing detail" not in capsys.readouterr().err, (
        "stderr must not be mirrored when the caller opts out"
    )


def test_timeout_covers_a_blocked_stdin_write() -> None:
    """A child that never reads a full pipe cannot outlive the deadline."""
    started = time.monotonic()
    payload = "x" * 1_000_000

    context = SubprocessContext(stdin_data=payload, timeout=0.2)

    with pytest.raises(CommandTimeoutError, match="deadline"):
        invoke_via_subprocess(
            sys.executable, ("-c", "import time; time.sleep(30)"), context
        )

    elapsed = time.monotonic() - started
    assert elapsed < 10.0, "the deadline must cover stdin delivery, not start after it"


def test_timeout_terminates_and_reports_the_deadline() -> None:
    """A command that outlives its deadline is terminated and reported."""
    started = time.monotonic()

    with pytest.raises(CommandTimeoutError, match="deadline") as excinfo:
        subprocess_runner(
            (sys.executable, "-c", "import time; time.sleep(30)"),
            controls=CaptureControls(timeout=0.2),
        )

    elapsed = time.monotonic() - started
    assert excinfo.value.timeout == 0.2, "the error must name the deadline"
    assert elapsed < 5.0, (
        "the runner must terminate the child rather than wait for its own "
        "sleep to finish"
    )


def test_capture_cap_truncates_without_blocking_the_child(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A chatty child is truncated, and the cap does not stall its output."""
    script = "import sys; sys.stdout.write('x' * 20000)"

    exit_code, stdout, stderr = subprocess_runner(
        (sys.executable, "-c", script),
        controls=CaptureControls(max_capture_chars=4096),
    )

    assert exit_code == 0, "the child must still complete"
    assert not stderr, "the child writes nothing to stderr"
    assert 0 < len(stdout) <= 4096, "capture must stay within the cap"
    mirrored = capsys.readouterr().out
    assert mirrored.count("x") == 20000, "mirroring must continue past the capture cap"


@pytest.mark.parametrize(
    "timeout",
    [0.0, -1.0, float("nan")],
    ids=["zero", "negative", "nan"],
)
def test_capture_controls_reject_an_unusable_deadline(timeout: float) -> None:
    """A deadline that cannot expire, or never expires, expresses no bound."""
    with pytest.raises(ValueError, match="finite positive number"):
        CaptureControls(timeout=timeout)


def test_capture_controls_reject_a_negative_cap() -> None:
    """A negative cap would look like a limit while capturing nothing."""
    with pytest.raises(ValueError, match="max_capture_chars must be non-negative"):
        CaptureControls(max_capture_chars=-1)


def test_drain_failure_is_not_reported_as_a_deadline_expiry() -> None:
    """A pipe held open after the child exits is reported on its own terms."""
    from lading.runtime import CommandDrainError
    from lading.runtime.deadline import InvocationOutcome, raise_if_undrained

    outcome = InvocationOutcome(exit_code=0, expired=False, drained=False)

    with pytest.raises(CommandDrainError, match="pipes did not close"):
        raise_if_undrained("git", outcome, timeout=60.0)


def test_deadline_expiry_names_the_program_and_timeout() -> None:
    """An expired deadline reports the deadline that expired."""
    from lading.runtime.deadline import InvocationOutcome, raise_if_undrained

    outcome = InvocationOutcome(exit_code=-1, expired=True, drained=True)

    with pytest.raises(CommandTimeoutError, match="60s deadline"):
        raise_if_undrained("git", outcome, timeout=60.0)


def test_timeout_reports_the_cleanup_that_followed_the_deadline() -> None:
    """A timed-out call names the deadline, and separately the cleanup after it."""
    from lading.runtime.deadline import InvocationOutcome, raise_if_undrained

    outcome = InvocationOutcome(exit_code=-1, expired=True, drained=True)

    with pytest.raises(CommandTimeoutError) as excinfo:
        raise_if_undrained("git", outcome, timeout=0.5, termination_seconds=0.125)

    # The deadline stays the configured one; cleanup time is reported beside
    # it, so a short deadline does not silently read as a long one.
    assert excinfo.value.timeout == 0.5, "the deadline must be reported unchanged"
    assert excinfo.value.termination_seconds == 0.125, (
        "the cleanup cost must be reported on its own"
    )
    assert "0.5s deadline" in str(excinfo.value), (
        "the message must still name the configured deadline"
    )
    assert "0.12s of cleanup" in str(excinfo.value), (
        "the message must account for the time spent terminating the child"
    )


def test_the_wait_honours_the_budget_it_is_given() -> None:
    """One absolute deadline covers writer startup, the wait, and the drain.

    The wait is handed what is left of the invocation's deadline. Given a
    generous ``context.timeout`` but a tiny remaining budget, it must expire on
    the budget, proving it does not start a fresh timeout of its own.
    """
    from lading.runtime import subprocess_wait

    # The command is a literal defined here, so there is no untrusted input.
    # The command is a literal defined here, so there is no untrusted input.
    # The handle is closed by the finally block rather than a `with` statement,
    # because the point of the test is what the wait does to a live process.
    process = subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true]  # pylint: disable=consider-using-with
        [_SHELL, "-c", "sleep 30"], start_new_session=True
    )
    context = SubprocessContext(timeout=30.0)
    started = time.monotonic()
    try:
        outcome = subprocess_wait._wait_with_deadline(process, context, 0.2)
        elapsed = time.monotonic() - started
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()

    assert outcome.expired is True, "the passed budget must decide the deadline"
    assert elapsed < 5.0, (
        "a 0.2s budget must expire quickly even when the context allows 30s"
    )


def test_a_real_timeout_reports_the_cleanup_it_actually_spent() -> None:
    """The reported cleanup comes from a real timed-out invocation.

    A stubbed ``termination_seconds`` would not prove the measurement, so this
    runs a child that ignores ``SIGTERM`` until the escalation kills it and
    reads the value off the raised error.
    """
    script = "(trap '' TERM; sleep 30) & wait"

    with pytest.raises(CommandTimeoutError) as excinfo:
        subprocess_runner(
            (_SHELL, "-c", script),
            controls=CaptureControls(timeout=0.3),
        )

    measured = excinfo.value.termination_seconds
    assert measured > 0.0, (
        "a timed-out invocation must report the time its termination cost"
    )
    assert measured < 5.0, (
        "the reported cleanup must be bounded by the granted grace, not unbounded"
    )
    assert "of cleanup" in str(excinfo.value), (
        "the message must account for the cleanup that followed the deadline"
    )


def test_a_short_deadline_bounds_cleanup_rather_than_multiplying_it() -> None:
    """Termination grace is scaled to the deadline instead of always two seconds."""
    wait_module = importlib.import_module("lading.runtime.subprocess_wait")
    grant = wait_module._granted_grace
    standard = importlib.import_module(
        "lading.runtime.deadline"
    ).TERMINATE_GRACE_SECONDS

    short = grant(SubprocessContext(timeout=0.2))
    long = grant(SubprocessContext(timeout=60.0))

    assert short < 0.5, "a 0.2s deadline must not wait a multi-second grace"
    assert long == standard, "a long deadline keeps the standard grace"
    assert grant(SubprocessContext()) == standard, (
        "an untimed invocation keeps the standard grace"
    )


def test_relay_drain_shares_one_budget_across_threads() -> None:
    """Two threads cannot each consume the whole drain budget."""
    import threading

    from lading.runtime import deadline

    stop = threading.Event()
    threads = [threading.Thread(target=stop.wait, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    started = time.monotonic()
    try:
        drained = deadline.drain_relay_threads(threads, budget=0.2)
        elapsed = time.monotonic() - started
    finally:
        stop.set()
        for thread in threads:
            thread.join()

    assert drained is False, "a thread still running means the drain is incomplete"
    assert elapsed < 0.4, "the budget must be shared, not granted per thread"


_PROC_AVAILABLE = Path("/proc/self/stat").exists()

requires_proc = pytest.mark.skipif(
    not _PROC_AVAILABLE,
    reason="a zombie-aware liveness probe needs /proc",
)


def _pid_is_alive(pid: int) -> bool:
    """Return whether ``pid`` names a process that is still running.

    ``os.kill(pid, 0)`` also succeeds for a zombie: a process the timeout
    killed but whose new parent has not reaped it yet. The ``/proc`` state
    field distinguishes "stopped running" from "still exists", so the
    assertion measures termination rather than reaping by a third party.

    Returns
    -------
    bool
        Whether the process is running rather than merely present.
    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except FileNotFoundError, ProcessLookupError:
        return False
    # The state follows the parenthesised command name, which may itself
    # contain spaces and parentheses.
    fields = stat.rpartition(")")[2].split()
    return bool(fields) and fields[0] != "Z"


_DESCENDANT_CASES = [
    pytest.param(
        "sleep 30 & echo $! > {pid_file}; wait",
        5.0,
        "the descendant must be terminated with the group",
        id="cooperative",
    ),
    pytest.param(
        "(trap '' TERM; sleep 30) & echo $! > {pid_file}; wait",
        8.0,
        "a descendant that ignores SIGTERM must still be killed",
        id="ignores-term",
    ),
]


@requires_proc
@pytest.mark.parametrize(("template", "patience", "reason"), _DESCENDANT_CASES)
def test_timeout_terminates_the_whole_process_group(
    tmp_path: Path, template: str, patience: float, reason: str
) -> None:
    """A timed-out invocation leaves no descendant of its group running."""
    pid_file = tmp_path / "descendant.pid"
    script = template.format(pid_file=shlex.quote(str(pid_file)))

    with pytest.raises(CommandTimeoutError):
        subprocess_runner((_SHELL, "-c", script), controls=CaptureControls(timeout=0.6))

    pid = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + patience
    while time.monotonic() < deadline and _pid_is_alive(pid):
        time.sleep(0.05)
    assert not _pid_is_alive(pid), reason
