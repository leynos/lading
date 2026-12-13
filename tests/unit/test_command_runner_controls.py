"""Tests for the cuprum-backed runner's stream and deadline controls.

The release-provenance probe needs both: a remote that stalls must not hold a
release open, and a Git diagnostic that may carry credentials must not be
mirrored before it can be sanitized.

The runner now spawns through cuprum, so these tests exercise the adapter's own
decisions -- the environment mode, the process-group policy, the escalation
grace, and the head cap -- and the real-process behaviour they preserve. The
relay itself is covered by ``test_relay_observability.py`` and
``test_command_runner_encoding.py``.
"""

import shlex
import shutil
import sys
import time
from pathlib import Path

import pytest

from lading.runtime import (
    CaptureControls,
    CommandContext,
    CommandTimeoutError,
    subprocess_runner,
)
from lading.runtime.subprocess_runner import (
    _composed_environment,
    _process_group_policy,
    granted_grace,
    invoke_via_subprocess,
)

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


def test_echo_stdout_false_captures_without_mirroring(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A metadata-style call keeps stdout silent and stderr live."""
    script = "import sys; print('payload'); sys.stderr.write('live')"
    exit_code, stdout, stderr = subprocess_runner(
        (sys.executable, "-c", script), controls=CaptureControls(echo_stdout=False)
    )

    shown = capsys.readouterr()
    assert exit_code == 0, "the probe command must succeed"
    assert stdout == "payload\n", "stdout must still be captured"
    assert stderr == "live", "stderr must still be captured"
    assert "payload" not in shown.out, "stdout must not be mirrored when silenced"
    assert "live" in shown.err, "stderr stays live for a metadata-style call"


def test_timeout_covers_a_blocked_stdin_write() -> None:
    """A child that never reads a full pipe cannot outlive the deadline."""
    started = time.monotonic()
    payload = "x" * 1_000_000

    context = CommandContext(stdin_data=payload, timeout=0.2)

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


def test_deadline_expiry_names_the_program_and_timeout() -> None:
    """An expired deadline reports the deadline that expired."""
    error = CommandTimeoutError("git", 60.0)

    assert str(error) == (
        "Command 'git' exceeded its 60s deadline and was terminated"
    ), "the deadline error must name the program and the deadline"


def test_timeout_reports_the_cleanup_that_followed_the_deadline() -> None:
    """A timed-out call reports a bounded cleanup beside the deadline."""
    with pytest.raises(CommandTimeoutError) as excinfo:
        subprocess_runner(
            (_SHELL, "-c", "sleep 30"), controls=CaptureControls(timeout=0.3)
        )

    # The deadline stays the configured one; cleanup time is reported beside
    # it, so a short deadline does not silently read as a long one.
    assert excinfo.value.timeout == 0.3, "the deadline must be reported unchanged"
    assert excinfo.value.termination_seconds >= 0.0, (
        "the cleanup cost is measured, never negative"
    )
    assert "0.3s deadline" in str(excinfo.value), (
        "the message must still name the configured deadline"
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


def test_a_short_deadline_bounds_cleanup_rather_than_multiplying_it() -> None:
    """Termination grace is scaled to the deadline instead of always two seconds."""
    short = granted_grace(0.2)
    long = granted_grace(60.0)

    assert short < 0.5, "a 0.2s deadline must not wait a multi-second grace"
    assert long == 2.0, "a long deadline keeps the standard grace"
    assert granted_grace(None) == 2.0, "an untimed invocation keeps the standard grace"


def test_only_a_timed_posix_invocation_owns_its_process_group() -> None:
    """The process-group policy follows the deadline, exactly as before."""
    import os

    from cuprum import ProcessGroupPolicy

    assert _process_group_policy(None) is ProcessGroupPolicy.INHERIT, (
        "an untimed invocation must stay in the caller's group"
    )
    expected = (
        ProcessGroupPolicy.OWN_GROUP
        if os.name == "posix"
        else ProcessGroupPolicy.INHERIT
    )
    assert _process_group_policy(30.0) is expected, (
        "a timed invocation must own a group on POSIX so the deadline reaches "
        "descendants, and fall back to the parent's group elsewhere"
    )


def test_none_inherits_the_parent_environment_with_the_c_locale() -> None:
    """``env=None`` copies the parent; the C locale pins are added."""
    import os

    composed = _composed_environment(None)

    assert composed["PATH"] == os.environ.get("PATH"), (
        "the parent environment must be inherited, not replaced"
    )
    assert (composed["LC_ALL"], composed["LANG"], composed["LANGUAGE"]) == (
        "C",
        "C",
        "",
    ), "the C locale must be pinned so failures classify on English text"


def test_a_supplied_mapping_replaces_the_parent_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A supplied mapping removes unlisted parent variables entirely."""
    monkeypatch.setenv("LADING_PARENT_SENTINEL", "inherited")

    composed = _composed_environment({"LADING_SUPPLIED": "yes"})

    assert "LADING_PARENT_SENTINEL" not in composed, (
        "a supplied mapping must replace the parent environment, not overlay it"
    )
    assert composed["LADING_SUPPLIED"] == "yes", "the supplied value must survive"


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


def test_a_blocked_console_reader_cannot_stall_a_timed_call() -> None:
    """Echo is delivered off the loop, so a stalled reader cannot hold teardown.

    Cuprum's synchronous sink path lets a parent stream that stops reading
    block the event loop, which postpones cancellation and teardown of a
    timed-out child. The adapter selects bounded off-loop delivery so a blocked
    ``write`` is abandoned as a daemon thread rather than stalling the run.
    """
    import io
    import threading

    release = threading.Event()

    class _BlockingSink(io.TextIOBase):
        """Mirror sink whose first write blocks until the test releases it."""

        def write(self, payload: str, /) -> int:
            """Block the delivering thread, modelling a stalled console."""
            release.wait(30)
            return len(payload)

    sink = _BlockingSink()
    original_stdout = sys.stdout
    sys.stdout = sink
    try:
        started = time.monotonic()
        exit_code, _stdout, _stderr = subprocess_runner(
            (sys.executable, "-c", "print('x'); import time; time.sleep(0.05)"),
            controls=CaptureControls(timeout=2.0),
        )
        elapsed = time.monotonic() - started
    finally:
        sys.stdout = original_stdout
        release.set()

    assert exit_code == 0, "the child exits successfully"
    assert elapsed < 5.0, (
        "a blocked console reader must not stall the run past its deadline"
    )


def test_capture_cap_bounds_retention_during_the_drain() -> None:
    """A capped invocation retains only the head, and memory stays bounded.

    The provenance probe caps a noisy remote helper's output. cuprum's own
    capture keeps the whole stream, so the adapter turns it off for a capped
    call and lets the facade accumulate the head while the child drains. This
    checks the returned head, the fail-closed truncation the probe relies on,
    and that a large child does not blow the retained size past the cap.
    """
    script = "import sys; sys.stdout.write('x' * 200000)"

    exit_code, stdout, stderr = subprocess_runner(
        (sys.executable, "-c", script),
        controls=CaptureControls(max_capture_chars=4096, echo_stdout=False),
    )

    assert exit_code == 0, "the child must complete"
    assert not stderr, "the child writes nothing to stderr"
    assert stdout == "x" * 4096, (
        "the retained head must be exactly the cap, which the probe reads as "
        "truncation and fails closed on"
    )


def test_capped_capture_retains_both_streams_exactly() -> None:
    """A capped capture retains an exact head on both streams, off the lossy queue.

    Capped capture runs through the facade on cuprum's echo channel and, unlike
    the uncapped path, does not use the bounded delivery queue, because that
    queue may drop a payload the facade must retain. Both streams still capture
    their exact bounded head.
    """
    script = "import sys; sys.stdout.write('O' * 50000); sys.stderr.write('diag-line')"

    exit_code, stdout, stderr = subprocess_runner(
        (sys.executable, "-c", script),
        controls=CaptureControls(max_capture_chars=4096),
    )

    assert exit_code == 0, "the child must complete"
    assert stdout == "O" * 4096, "the capped stdout head must be retained exactly"
    assert stderr == "diag-line", "the short stderr must be retained in full"
