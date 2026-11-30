"""Subprocess-backed implementation of the command runner port."""

import collections.abc as cabc
import logging
import subprocess
import sys
import threading
import typing as typ
from pathlib import Path

from lading.runtime.command_errors import CommandSpawnError
from lading.runtime.process_env import log_subprocess_environment, normalize_environment
from lading.runtime.runner import CaptureControls
from lading.runtime.subprocess_types import SubprocessContext
from lading.runtime.subprocess_wait import (
    _drain_stdin_and_wait,
    _isolates_process_group,
)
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
