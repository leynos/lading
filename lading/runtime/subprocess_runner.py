"""Subprocess-backed implementation of the command runner port."""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import typing as typ
from pathlib import Path

from lading.runtime.command_errors import CommandSpawnError
from lading.runtime.deadline import (
    TERMINATE_GRACE_SECONDS,
    InvocationOutcome,
    await_group_exit,
    drain_relay_threads,
    raise_if_undrained,
    terminate_and_reap,
)
from lading.runtime.process_env import log_subprocess_environment, normalize_environment
from lading.runtime.runner import CaptureControls
from lading.utils.process import c_locale_env, log_command_invocation
from lading.utils.redaction import redact_text

from .stream_relay import RelayCapture, relay_decoded
from .stream_relay import TextSink as _TextSink
from .stream_relay import format_thread_name as _format_thread_name
from .stream_relay import write_to_relay_sink as _write_to_relay_sink

if typ.TYPE_CHECKING:
    from .relay_events import StreamName

_LOGGER = logging.getLogger(__name__)


def _spawn_error(
    program: str, reason: OSError, secrets: tuple[str, ...]
) -> CommandSpawnError:
    """Return the spawn failure with ``secrets`` hidden from its text and cause.

    Returns
    -------
    CommandSpawnError
        The original details when nothing is hidden, else redacted ones.
    """
    shown = redact_text(str(reason), secrets), redact_text(program, secrets)
    if shown == (str(reason), program):
        return CommandSpawnError(program, reason)
    return CommandSpawnError(shown[1], OSError(shown[0]))


@dc.dataclass(frozen=True, slots=True)
class SubprocessContext:
    """Execution context for subprocess invocations."""

    cwd: Path | None = None
    env: cabc.Mapping[str, object] | None = None
    stdin_data: str | None = None
    echo_stdout: bool = True
    echo_stderr: bool = True
    timeout: float | None = None
    max_capture_chars: int | None = None
    secrets: tuple[str, ...] = ()


def subprocess_runner(
    command: cabc.Sequence[str],
    *,
    cwd: Path | None = None,
    env: cabc.Mapping[str, object] | None = None,
    controls: CaptureControls | None = None,
) -> tuple[int, str, str]:
    r"""Execute ``command`` in a subprocess.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments to execute.
    cwd : Path | None
        Optional working directory for the subprocess.
    env : cabc.Mapping[str, object] | None
        Optional environment mapping. Non-string values (``int``, ``Path``)
        become ``str()``; :func:`lading.utils.process.c_locale_env` then pins
        the C locale so failure classification ignores the operator's language.
    controls : CaptureControls | None
        Optional stream and deadline controls; :data:`None` mirrors both
        streams and waits indefinitely.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Raises
    ------
    ValueError
        If ``command`` is empty.
    CommandSpawnError
        If the program cannot be spawned.
    CommandTimeoutError
        If the deadline expires; the child is terminated and reaped first.

    Examples
    --------
    >>> subprocess_runner(["echo", "hello"])  # doctest: +SKIP
    (0, 'hello\n', '')
    """
    active_controls = controls or CaptureControls()
    context = SubprocessContext(
        cwd=cwd,
        env=env,
        echo_stdout=active_controls.echo_stdout,
        echo_stderr=active_controls.echo_stderr,
        timeout=active_controls.timeout,
        max_capture_chars=active_controls.max_capture_chars,
    )
    return run_logged(command, context)


def run_logged(
    command: cabc.Sequence[str], context: SubprocessContext
) -> tuple[int, str, str]:
    """Log ``command`` as an external invocation, then run it under ``context``.

    This is the one place the ``Running external command`` line is emitted, so
    every runner built on it (including the redacting one) logs identically.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Raises
    ------
    ValueError
        If ``command`` is empty.
    CommandSpawnError
        If the program cannot be spawned.
    CommandTimeoutError
        If the deadline expires; the child is terminated and reaped first.
    """
    # An argument can carry a credential too, so the logged line is scrubbed.
    shown = [redact_text(argument, context.secrets) for argument in command]
    # The working directory is shown too, so it is scrubbed; the process still
    # runs in the real one.
    cwd = (
        None
        if context.cwd is None
        else Path(redact_text(str(context.cwd), context.secrets))
    )
    log_command_invocation(_LOGGER, shown, cwd)
    program, args = split_command(command)
    return invoke_via_subprocess(program, args, context)


def split_command(command: cabc.Sequence[str]) -> tuple[str, tuple[str, ...]]:
    """Return the program and argument tuple for ``command``.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments to split.

    Returns
    -------
    tuple[str, tuple[str, ...]]
        Program name and immutable argument tuple.

    Raises
    ------
    ValueError
        If ``command`` is empty.

    Examples
    --------
    >>> split_command(["git", "status", "--short"])
    ('git', ('status', '--short'))
    """
    if not command:
        message = "Command sequence must contain at least one entry"
        raise ValueError(message)
    program = command[0]
    args = tuple(command[1:])
    return program, args


def _isolates_process_group(context: SubprocessContext) -> bool:
    """Whether this invocation runs in its own process group.

    A timed invocation does on POSIX, so the deadline can signal descendants
    that inherited its pipes. Spawning, the deadline timer, and the interrupt
    handler all consult this one predicate, so they cannot disagree about
    whether a group exists.

    Returns
    -------
    bool
        Whether the invocation runs in its own process group.
    """
    return context.timeout is not None and os.name == "posix"


def _spawn_process(
    program: str,
    command: tuple[str, ...],
    context: SubprocessContext,
    normalized_env: dict[str, str] | None,
) -> subprocess.Popen[bytes]:
    """Create a ``Popen`` instance, mapping ``OSError`` to ``CommandSpawnError``.

    A timed invocation starts in its own process group on POSIX, so the
    deadline can terminate descendants that inherited its pipes as well as the
    immediate child. Untimed invocations keep the default process group, so
    terminal signals reach the child exactly as before.

    Returns
    -------
    subprocess.Popen[bytes]
        The spawned process.

    Raises
    ------
    CommandSpawnError
        If the program cannot be started.
    """
    isolate_group = _isolates_process_group(context)
    try:
        # This path owns `Popen` directly so relay threads can drain both pipes
        # before the function returns. S603 is mitigated because `command` is a
        # pre-split sequence and the default `shell=False` is used.
        return subprocess.Popen(  # ruff: ignore[subprocess-without-shell-equals-true] # pylint: disable=consider-using-with
            command,
            cwd=None if context.cwd is None else str(context.cwd),
            env=normalized_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.PIPE if context.stdin_data is not None else None,
            start_new_session=isolate_group,
        )
    except OSError as exc:
        error = _spawn_error(program, exc, context.secrets)
        raise error from (exc if error.reason is exc else None)


def _remaining(deadline: float | None) -> float | None:
    """Return the seconds left before ``deadline``, or ``None`` when unbounded."""
    return None if deadline is None else max(0.0, deadline - time.monotonic())


def _start_stdin_writer(
    process: subprocess.Popen[bytes], context: SubprocessContext
) -> threading.Thread | None:
    """Deliver ``stdin_data`` from a daemon thread, returning that thread.

    The write runs off the calling thread because a child that never reads a
    payload larger than the pipe buffer would otherwise block the caller
    indefinitely. Terminating the child at the deadline closes its end of the
    pipe, so the writer receives a broken pipe and exits. A descendant that
    keeps the read end open cannot hold the caller: the writer is a daemon and
    the caller reports the failure from its own deadline.

    Returns
    -------
    threading.Thread | None
        The writer thread, or :data:`None` when there is no payload.
    """
    if context.stdin_data is None or process.stdin is None:
        return None
    payload = context.stdin_data.encode("utf-8")
    stdin = process.stdin

    def write_payload() -> None:
        """Write the payload, tolerating a peer that closed the pipe."""
        try:
            stdin.write(payload)
            stdin.close()
        except BrokenPipeError, OSError, ValueError:
            _LOGGER.debug("Process closed stdin before all data was written")

    thread = threading.Thread(
        target=write_payload,
        name=_format_thread_name("stdin", "stdout"),
        daemon=True,
    )
    thread.start()
    return thread


def _kill_remaining_group(
    process: subprocess.Popen[bytes],
    context: SubprocessContext,
    *,
    reserved: bool,
) -> None:
    """Kill this invocation's process group, when its ID is still reserved.

    This is the escalation of last resort, reached only when a descendant still
    holds a pipe after the bounded drain, or when an interrupt abandons the
    drain.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child whose group is signalled.
    context : SubprocessContext
        The invocation's execution context.
    reserved : bool
        Whether the child is still unreaped, so its process-group ID provably
        belongs to this invocation. When it has been reaped the ID may already
        have been recycled, and no userspace call can tell an unrelated group
        apart from this one, so the escalation is skipped instead of risking a
        signal to someone else's process.
    """
    if not _isolates_process_group(context):
        return
    if not reserved:
        # The leader is gone and its ID may be recycled; leave it alone.
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        # The group is empty, so there is nothing left to kill.
        return
    except PermissionError:
        # The group now belongs to another user's process, which means the ID
        # was reused: signalling further would hit an unrelated group.
        _LOGGER.warning(
            "Refusing to kill process group %s: it no longer belongs to this "
            "invocation",
            process.pid,
        )


def _granted_grace(context: SubprocessContext) -> float:
    """Return how long a timed-out child gets between ``SIGTERM`` and ``SIGKILL``.

    The invocation deadline bounds delivering stdin and waiting, not the
    cleanup that follows it. A caller that asked for a sub-second deadline
    still gets a usable escalation window, but cleanup never turns a short
    deadline into a long one: the child is granted a share of what it was
    asked to wait, capped by the standard grace.

    Returns
    -------
    float
        Seconds to allow between ``SIGTERM`` and ``SIGKILL``.
    """
    if context.timeout is None:
        return TERMINATE_GRACE_SECONDS
    return min(TERMINATE_GRACE_SECONDS, max(context.timeout / 5, 0.1))


@dc.dataclass(frozen=True, slots=True)
class _WaitOutcome:
    """How the wait ended, and whether the child still needs reaping.

    Attributes
    ----------
    exit_code : int
        Exit status, or ``-1`` while the child is still unreaped.
    expired : bool
        Whether the deadline fired.
    termination_seconds : float
        Time spent terminating and reaping the child after the deadline.
    reaped : bool
        Whether the child has been reaped. A timed invocation on POSIX leaves
        it unreaped so its process-group ID stays reserved for the drain-time
        group signal.
    """

    exit_code: int
    expired: bool
    termination_seconds: float = 0.0
    reaped: bool = True


def _wait_with_deadline(
    process: subprocess.Popen[bytes], context: SubprocessContext
) -> _WaitOutcome:
    """Wait for ``process``, terminating its group if the deadline expires.

    This thread owns termination, so the child and its process group are
    signalled and reaped exactly once, and only after that does the caller see
    the child reaped. A timer thread would race this wait for the child's exit
    and could signal a group ID the wait had already released.

    On POSIX a timed invocation is observed with ``WNOWAIT`` rather than
    reaped, so the group ID stays reserved until the drain has finished and the
    caller decides whether the group still needs a signal.

    Returns
    -------
    _WaitOutcome
        The exit status, whether the deadline expired, what termination cost,
        and whether the child still needs reaping.
    """
    isolates = _isolates_process_group(context)
    if isolates and context.timeout is not None:
        deadline = time.monotonic() + context.timeout
        observed = await_group_exit(process, deadline)
        if observed is None:
            # Something else reaped the child, so no group reservation can be
            # assumed; reap and record the status, without a later signal.
            process.wait()
            return _WaitOutcome(
                exit_code=process.returncode if process.returncode is not None else -1,
                expired=False,
            )
        if observed:
            # Exited, deliberately unreaped: the group ID stays reserved.
            return _WaitOutcome(exit_code=-1, expired=False, reaped=False)
        started = time.monotonic()
        terminate_and_reap(process, isolate_group=True, grace=_granted_grace(context))
        return _WaitOutcome(
            exit_code=process.returncode if process.returncode is not None else -1,
            expired=True,
            termination_seconds=time.monotonic() - started,
        )
    try:
        return _WaitOutcome(process.wait(timeout=context.timeout), expired=False)
    except subprocess.TimeoutExpired:
        started = time.monotonic()
        terminate_and_reap(
            process, isolate_group=isolates, grace=_granted_grace(context)
        )
        return _WaitOutcome(
            exit_code=process.returncode if process.returncode is not None else -1,
            expired=True,
            termination_seconds=time.monotonic() - started,
        )
    except BaseException:
        # A timed invocation runs in its own session, so the caller's terminal
        # signal never reached it. Release the child and its group first.
        if context.timeout is not None:
            terminate_and_reap(
                process, isolate_group=isolates, grace=_granted_grace(context)
            )
        raise


def _drain_stdin_and_wait(
    process: subprocess.Popen[bytes],
    context: SubprocessContext,
    threads: list[threading.Thread],
    *,
    program: str,
) -> int:
    """Feed ``stdin_data``, wait within the deadline, and drain the relays."""
    deadline = None if context.timeout is None else time.monotonic() + context.timeout
    # The writer runs off this thread, so the wait below still measures the
    # whole invocation even when stdin delivery blocks.
    writer = _start_stdin_writer(process, context)
    drained = True
    outcome = _WaitOutcome(exit_code=-1, expired=False)
    drain_started = 0.0
    try:
        outcome = _wait_with_deadline(process, context)
        drain_started = time.monotonic()
    finally:
        # Everything below spends only what is left of the deadline, so a
        # descendant holding a pipe cannot extend a timed call past its bound.
        try:
            if writer is not None:
                writer.join(timeout=_remaining(deadline))
            drained = drain_relay_threads(threads, budget=_remaining(deadline))
        except BaseException:
            # An interrupt during the drain leaves a timed invocation's group
            # running in its own session, where no terminal signal reaches it.
            _kill_remaining_group(process, context, reserved=not outcome.reaped)
            if not outcome.reaped:
                process.wait()
            raise
        # A writer still blocked after its share of the budget means stdin was
        # not delivered, so the invocation did not complete cleanly either.
        if writer is not None and writer.is_alive():
            drained = False
        if not drained:
            # A descendant still holds a pipe. The signal is sent only when the
            # leader is still unreaped, so the group ID is provably reserved.
            _kill_remaining_group(process, context, reserved=not outcome.reaped)
        if not outcome.reaped:
            # Reap last, after any group signal, so the ID stays reserved.
            process.wait()
    exit_code = (
        process.returncode if process.returncode is not None else outcome.exit_code
    )
    # Cleanup runs after the deadline by design, so its cost is reported
    # beside the deadline rather than silently added to the caller's wait.
    drain_seconds = 0.0 if drain_started == 0.0 else time.monotonic() - drain_started
    raise_if_undrained(
        program,
        InvocationOutcome(
            exit_code=exit_code, expired=outcome.expired, drained=drained
        ),
        timeout=context.timeout,
        termination_seconds=(
            0.0 if not outcome.expired else outcome.termination_seconds + drain_seconds
        ),
    )
    return exit_code


def invoke_via_subprocess(
    program: str,
    args: tuple[str, ...],
    context: SubprocessContext,
) -> tuple[int, str, str]:
    r"""Spawn ``program`` with ``args`` while proxying its output streams.

    Parameters
    ----------
    program : str
        Program to execute.
    args : tuple[str, ...]
        Arguments to pass to ``program``.
    context : SubprocessContext
        Working directory, environment, and optional stdin payload.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Raises
    ------
    CommandSpawnError
        If ``program`` cannot be spawned.
    CommandTimeoutError
        If ``context.timeout`` expires; the child is terminated and reaped.

    Examples
    --------
    >>> context = SubprocessContext()
    >>> invoke_via_subprocess("echo", ("hello",), context)  # doctest: +SKIP
    (0, 'hello\n', '')
    """
    command = (program, *args)
    # The command line itself is logged once, at INFO, by
    # ``subprocess_runner`` via ``log_command_invocation``; only the
    # environment overrides are worth an extra DEBUG record here.
    log_subprocess_environment(context.env)
    normalized_env = c_locale_env(normalize_environment(context.env))
    process = _spawn_process(program, command, context, normalized_env)
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    threads = [
        _start_relay(
            program,
            process.stdout,
            sys.stdout if context.echo_stdout else None,
            RelayCapture(
                stdout_chunks, "stdout", context.secrets, context.max_capture_chars
            ),
        ),
        _start_relay(
            program,
            process.stderr,
            sys.stderr if context.echo_stderr else None,
            RelayCapture(
                stderr_chunks, "stderr", context.secrets, context.max_capture_chars
            ),
        ),
    ]
    exit_code = _drain_stdin_and_wait(process, context, threads, program=program)
    return exit_code, "".join(stdout_chunks), "".join(stderr_chunks)


def _start_relay(
    program: str,
    source: typ.IO[bytes] | None,
    sink: _TextSink | None,
    capture: RelayCapture,
) -> threading.Thread:
    """Start the daemon thread that relays and captures one stream.

    Returns
    -------
    threading.Thread
        The started relay thread.
    """
    thread = threading.Thread(
        target=relay_decoded,
        args=(source, sink, capture),
        name=_format_thread_name(program, capture.stream),
        daemon=True,
    )
    thread.start()
    return thread


def write_to_sink(
    sink: _TextSink | None,
    payload: str,
    stream: StreamName,
) -> _TextSink | None:
    """Write ``payload`` to ``sink`` without corrupting Unicode output.

    Parameters
    ----------
    sink : _TextSink | None
        Text stream to write to, or :data:`None`.
    payload : str
        Text to write.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the relayed child stream.

    Returns
    -------
    TextIO | None
        The original sink when it remains usable, otherwise :data:`None`.

    Raises
    ------
    OSError
        If writing to or flushing ``sink`` fails for a reason other than a
        broken pipe.
    ValueError
        If writing to or flushing a closed ``sink`` fails.

    Examples
    --------
    >>> import io
    >>> sink = io.StringIO()
    >>> write_to_sink(sink, "hello", "stdout") is sink
    True
    >>> sink.getvalue()
    'hello'
    """
    active_sink, _binary_sink = _write_to_relay_sink(sink, None, stream, payload)
    return active_sink
