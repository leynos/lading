"""Cuprum-backed implementation of the command runner port.

This module is lading's single production process edge. Everything lading runs
-- ``cargo``, ``git``, the configured ``sccache`` wrapper, and any executable a
test names through the same port -- is spawned here, through cuprum's public
API, and every result and failure leaves through the ``CommandRunner`` port's
``(exit_code, stdout, stderr)`` tuple or a
:mod:`lading.runtime.command_errors` type. No caller sees a cuprum object.

The behaviour reproduced here is recorded as requirements R1 to R5 in
``docs/lading-design.md`` §7.6 and in
[ADR-015](../../docs/adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md).
Three of them shape the code below more than the rest.

* **Environment (R2).** A caller's ``env=None`` means "inherit the parent
  environment with the C locale pinned"; a supplied mapping means "replace it
  exactly". Cuprum's ``EnvMode.REPLACE`` starts from an empty environment, so
  the adapter composes the parent environment itself before the call and never
  mutates ``os.environ``.
* **Authorization and resolution (R3).** Cuprum authorizes a *program* and
  resolves it separately. The adapter builds one per-invocation catalogue that
  carries :data:`~lading.utils.commands.LADING_CATALOGUE`'s programmes plus the
  exact program this call named, activates that same catalogue, and refuses to
  run a program an enclosing scope has bound to another file.
* **Echo (R4).** Cuprum prefers a sink attribute named ``buffer`` and writes
  raw bytes to it, which would bypass lading's encoding-fallback decision and
  its ADR-007 event. The adapter therefore hands cuprum
  :class:`~lading.runtime.echo_facade.EchoFacade` objects, which expose only
  ``write`` and ``flush`` and delegate to
  :func:`lading.runtime.stream_relay.write_to_relay_sink`.

A failed launch is still :class:`CommandSpawnError`, because existing callers
translate one naming ``cargo`` into ``CargoExecutableNotFoundError``. A
catalogue, scope, resolver, or binding rejection is the new
:class:`CommandPreparationError` instead, so a policy decision is never
reported as a missing binary.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import sys
import time
import typing as typ
from pathlib import Path

from cuprum import (
    BoundedDelivery,
    BrokenPipePolicy,
    CommandResult,
    ExecutionContext,
    ForbiddenProgramError,
    ProcessGroupPolicy,
    Program,
    RunOutputOptions,
    StdinInput,
    TimeoutExpired,
    UnknownProgramError,
    current_context,
    scoped,
    sh,
)
from cuprum.context import EnvMode
from cuprum.executable_binding import ExecutableResolutionError

from lading.runtime.command_context import CommandContext
from lading.runtime.command_errors import (
    CommandPreparationError,
    CommandSpawnError,
    CommandTimeoutError,
)
from lading.runtime.echo_facade import EchoFacade
from lading.runtime.process_env import log_subprocess_environment, normalize_environment
from lading.runtime.runner import CaptureControls
from lading.utils.commands import catalogue_for
from lading.utils.process import c_locale_env, log_command_invocation
from lading.utils.redaction import redact_text

from .stream_relay import TextSink
from .stream_relay import write_to_relay_sink as _write_to_relay_sink

if typ.TYPE_CHECKING:
    from .relay_events import StreamName

_LOGGER = logging.getLogger(__name__)

#: Grace between SIGTERM and SIGKILL when a deadline expires, so a timed-out
#: invocation does not turn into an unbounded wait of its own.
TERMINATE_GRACE_SECONDS: typ.Final[float] = 2.0
#: Shortest usable escalation window; a sub-second deadline still gets one.
_MINIMUM_GRACE_SECONDS: typ.Final[float] = 0.1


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


def granted_grace(timeout: float | None) -> float:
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

    Examples
    --------
    >>> granted_grace(None)
    2.0
    >>> granted_grace(0.5) < 0.5
    True
    """
    if timeout is None:
        return TERMINATE_GRACE_SECONDS
    return min(TERMINATE_GRACE_SECONDS, max(timeout / 5, _MINIMUM_GRACE_SECONDS))


def _process_group_policy(timeout: float | None) -> ProcessGroupPolicy:
    """Return whether one invocation owns a process group.

    Only a timed invocation owns one, and only on POSIX, exactly as before:
    the deadline has to reach descendants that inherited the child's pipes,
    while an untimed invocation leaves the child in the caller's group so a
    terminal signal reaches it as it always has.

    Returns
    -------
    ProcessGroupPolicy
        ``OWN_GROUP`` for a timed POSIX invocation, otherwise ``INHERIT``.
    """
    if timeout is not None and os.name == "posix":
        return ProcessGroupPolicy.OWN_GROUP
    return ProcessGroupPolicy.INHERIT


def _composed_environment(
    env: cabc.Mapping[str, object] | None,
) -> dict[str, str]:
    """Return the exact child environment for one invocation.

    ``env=None`` copies the parent environment so the child inherits it; a
    supplied mapping replaces it. Either way the C locale is pinned, so a
    failure classified by matching English output is not defeated by the
    operator's language.

    Returns
    -------
    dict[str, str]
        The environment the child receives, with no unlisted parent variable.
    """
    return c_locale_env(normalize_environment(env))


#: Byte bound for cuprum's off-loop delivery queue. It only has to hold the
#: chunks a momentarily blocked console cannot take; it is not a capture bound,
#: and a chunk larger than it is dropped from presentation rather than stalling
#: the run.
_DELIVERY_QUEUE_BYTES: typ.Final[int] = 1 << 20
#: Grace to let the delivery worker drain at shutdown before its blocked writer
#: is abandoned as a daemon thread.
_DELIVERY_DRAIN_GRACE_SECONDS: typ.Final[float] = 1.0


def _output_options(context: CommandContext) -> RunOutputOptions:
    """Return the capture and echo policy for one invocation.

    The caller's ``echo_*`` flags select which streams are mirrored.
    ``max_echo_line_bytes=None`` restores lading's unbounded, chunk-for-chunk
    mirroring, because cuprum's default truncates each echoed line at 64 KiB.
    ``BEST_EFFORT`` is a second-line guard: the facade absorbs
    ``BrokenPipeError`` itself, so this should stay unfired.

    Capture depends on the caller's bound. An unbounded capture is left to
    cuprum, which keeps the complete stream, and echo is delivered to the
    facade off the run's event loop through a bounded queue so a console reader
    that stops draining cannot block the loop and hold cancellation or teardown
    open past the deadline. A bounded capture is different: cuprum would keep
    the whole stream in memory before a head-slice could be taken, so capture is
    turned off and the facade accumulates the head as the text arrives. That
    path must not use the delivery queue, because the queue may drop a payload
    under saturation and the facade would then miss bytes it must capture:
    capped calls therefore echo synchronously, and the bounded presentation risk
    is accepted for them alone.

    Returns
    -------
    RunOutputOptions
        Capture per :func:`_captures_in_cuprum`, echo per stream, unbounded
        mirroring, delivery on the uncapped path only, and broken-pipe
        tolerance.
    """
    cuprum_captures = _captures_in_cuprum(context)
    # A capped call hands capture to the facade, and the facade is fed by
    # cuprum's echo channel, so echo must be on for both streams even when the
    # caller asked to silence one. The facade itself mirrors only when the
    # caller wanted echo, so a silenced stream is captured but not shown.
    echo_to_facade = not cuprum_captures
    return RunOutputOptions(
        capture=cuprum_captures,
        echo_stdout=context.echo_stdout or echo_to_facade,
        echo_stderr=context.echo_stderr or echo_to_facade,
        max_echo_line_bytes=None,
        broken_pipe_policy=BrokenPipePolicy.BEST_EFFORT,
        # Delivery only on the cuprum-capture path. On the facade-capture path
        # it would let the queue drop a payload the facade must retain.
        delivery=(
            BoundedDelivery(
                max_queued_bytes=_DELIVERY_QUEUE_BYTES,
                drain_grace_s=_DELIVERY_DRAIN_GRACE_SECONDS,
            )
            if cuprum_captures
            else None
        ),
    )


def _captures_in_cuprum(context: CommandContext) -> bool:
    """Whether cuprum's own capture retains the streams for this invocation.

    An unbounded capture is left to cuprum, which keeps the complete stream and
    reports it on the result. A bounded capture is not: cuprum would retain the
    whole stream before a head-slice is taken, so the facade accumulates the
    head as the text arrives instead, and capture is turned off here.

    Returns
    -------
    bool
        :data:`True` when cuprum should capture, :data:`False` when the facade
        does.
    """
    return context.max_capture_chars is None


@dc.dataclass(frozen=True, slots=True)
class _Relay:
    """The two echo facades one invocation relays through.

    Bundling them keeps the adapter's helpers within the argument count a
    reviewer can hold, and names the pair as one thing: both facades serve the
    same run and are closed together.
    """

    stdout: EchoFacade
    stderr: EchoFacade

    def close(self) -> None:
        """Flush both facades' held-back redaction tails."""
        self.stdout.close()
        self.stderr.close()


def _relay_for(context: CommandContext) -> _Relay:
    """Return the two echo facades for one invocation.

    Returns
    -------
    _Relay
        A facade per stream, each mirroring only when the caller asked and each
        capped at the caller's ``max_capture_chars``.
    """
    # When cuprum owns capture the facade's accumulated copy is never read, so
    # cap it at zero to avoid retaining an output-sized duplicate; only when the
    # facade owns capture does it retain the caller's bounded head.
    cap = context.max_capture_chars if not _captures_in_cuprum(context) else 0
    return _Relay(
        EchoFacade(
            sys.stdout if context.echo_stdout else None,
            "stdout",
            context.secrets,
            max_capture_chars=cap,
        ),
        EchoFacade(
            sys.stderr if context.echo_stderr else None,
            "stderr",
            context.secrets,
            max_capture_chars=cap,
        ),
    )


def _execution_context(
    context: CommandContext,
    *,
    stdout_sink: EchoFacade,
    stderr_sink: EchoFacade,
) -> ExecutionContext:
    """Return cuprum's execution settings for one invocation.

    Returns
    -------
    ExecutionContext
        Exact-replacement environment, working directory, process-group
        policy, escalation grace, and the two relay facades.
    """
    return ExecutionContext(
        env=_composed_environment(context.env),
        env_mode=EnvMode.REPLACE,
        cwd=context.cwd,
        process_group=_process_group_policy(context.timeout),
        cancel_grace=granted_grace(context.timeout),
        # The facade implements the only two methods cuprum calls on a sink
        # (``write`` and ``flush``), but it is deliberately not an
        # ``io.TextIOBase`` and exposes no ``.buffer``. Typing it as ``IO[str]``
        # at this one boundary keeps the sink honest where it matters.
        stdout_sink=typ.cast("typ.IO[str]", stdout_sink),
        stderr_sink=typ.cast("typ.IO[str]", stderr_sink),
    )


def _stdin_source(context: CommandContext) -> StdinInput | None:
    """Return the stdin payload cuprum should deliver, if any.

    Returns
    -------
    StdinInput | None
        The caller's text payload, or :data:`None` to inherit the parent's
        standard input.
    """
    if context.stdin_data is None:
        return None
    return StdinInput(text=context.stdin_data)


def _refuse_binding(program: Program) -> None:
    """Refuse to run ``program`` when an enclosing scope has bound it.

    Authorization names a program and resolution names a file, and cuprum's
    bindings keep the two apart. An enclosing ``bind_executable`` for the same
    program is inherited by this scope, so the run would execute the bound file
    while the allowlist still authorized the registered one. Refusing every
    binding keeps the decision with registration.

    Raises
    ------
    CommandPreparationError
        If the program is bound by an enclosing scope.
    """
    if current_context().executable_binding(program) is None:
        return
    message = (
        f"{program!r} is bound by an enclosing scope; refusing to run an "
        "executable the catalogue did not authorize"
    )
    raise CommandPreparationError(program, RuntimeError(message))


def invoke_via_subprocess(
    program: str,
    args: tuple[str, ...],
    context: CommandContext,
) -> tuple[int, str, str]:
    """Run one command through cuprum and classify every failure.

    The caller owns the invocation record: :func:`run_logged` logs once and then
    calls this, and the cmd-mox passthrough calls it directly because it emits
    its own record.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Raises
    ------
    CommandPreparationError
        If the catalogue, the active scope, or an executable binding refuses
        the program.
    CommandSpawnError
        If the program cannot be started.
    CommandTimeoutError
        If the deadline expires, including while a descendant still holds a
        pipe after the child exited.
    """
    registered = Program(program)
    relay = _relay_for(context)
    try:
        result = _run_through_cuprum(registered, args, context, relay)
    finally:
        relay.close()
    stdout_text, stderr_text = _decoded_streams(context, result, relay)
    return result.exit_code, stdout_text, stderr_text


def _run_through_cuprum(
    registered: Program,
    args: tuple[str, ...],
    context: CommandContext,
    relay: _Relay,
) -> CommandResult:
    """Run one command through cuprum, translating every failure to a lading one.

    Returns
    -------
    CommandResult
        The finished run's result, whose capture may be cuprum's or the
        facade's depending on the caller's cap.

    Raises
    ------
    CommandPreparationError
        If the catalogue, the active scope, or a binding refuses the program.
    CommandSpawnError
        If the program cannot be started.
    CommandTimeoutError
        If the deadline expires.
    """
    catalogue = catalogue_for(registered)
    started = time.monotonic()
    try:
        with scoped(catalogue=catalogue):
            _refuse_binding(registered)
            command = sh.make(registered, catalogue=catalogue)(*args)
            return command.run_sync(
                output=_output_options(context),
                timeout=context.timeout,
                context=_execution_context(
                    context, stdout_sink=relay.stdout, stderr_sink=relay.stderr
                ),
                stdin=_stdin_source(context),
            )
    except TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        raise CommandTimeoutError(
            str(registered),
            exc.timeout,
            termination_seconds=max(0.0, elapsed - exc.timeout),
        ) from exc
    except (
        UnknownProgramError,
        ForbiddenProgramError,
        ExecutableResolutionError,
    ) as exc:
        # A policy rejection is not a missing binary. ``ForbiddenProgramError``
        # subclasses ``PermissionError``, so this clause must precede the spawn
        # one, and ``ExecutableResolutionError`` is a ``RuntimeError`` that a
        # blanket handler would miss entirely.
        raise CommandPreparationError(str(registered), exc) from exc
    except OSError as exc:
        # Every remaining launch failure is a spawn failure: absent or
        # non-executable files (``FileNotFoundError``/``PermissionError``), a
        # bad ``cwd``, and the exec-time errors such as ``ENOEXEC``,
        # ``E2BIG`` and ``EMFILE`` that a narrower clause would miss. The
        # preparation errors above are not ``OSError`` subclasses except
        # ``ForbiddenProgramError``, which is already caught and never reaches
        # here.
        error = _spawn_error(str(registered), exc, context.secrets)
        raise error from (exc if error.reason is exc else None)


def _decoded_streams(
    context: CommandContext,
    result: CommandResult,
    relay: _Relay,
) -> tuple[str, str]:
    """Return the decoded stdout and stderr for a finished run.

    Returns
    -------
    tuple[str, str]
        The captured streams, from cuprum when it captured and from the facade
        when the facade accumulated a bounded head.
    """
    if _captures_in_cuprum(context):
        captured = result.require_captured()
        return captured.stdout, captured.stderr
    # The facade accumulated the head while the stream drained, so its capture
    # is already bounded and needs no post-run slice.
    return relay.stdout.captured, relay.stderr.captured


def subprocess_runner(
    command: cabc.Sequence[str],
    *,
    cwd: Path | None = None,
    env: cabc.Mapping[str, object] | None = None,
    controls: CaptureControls | None = None,
) -> tuple[int, str, str]:
    r"""Execute ``command`` through cuprum.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments to execute.
    cwd : Path | None
        Optional working directory for the child.
    env : cabc.Mapping[str, object] | None
        Optional environment mapping. Non-string values (``int``, ``Path``)
        become ``str()``; :func:`lading.utils.process.c_locale_env` then pins
        the C locale so failure classification ignores the operator's language.
        :data:`None` inherits the parent environment with those pins.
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
    CommandPreparationError
        If the program is refused by the catalogue, the active scope, or an
        executable binding.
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
    context = CommandContext(
        cwd=cwd,
        env=env,
        echo_stdout=active_controls.echo_stdout,
        echo_stderr=active_controls.echo_stderr,
        timeout=active_controls.timeout,
        max_capture_chars=active_controls.max_capture_chars,
    )
    return run_logged(command, context)


def run_logged(
    command: cabc.Sequence[str], context: CommandContext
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
    CommandPreparationError
        If the program is refused by the catalogue, the active scope, or an
        executable binding.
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
    # The command line itself is logged once, above; only the environment
    # overrides are worth an extra DEBUG record here.
    log_subprocess_environment(context.env)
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


def write_to_sink(
    sink: TextSink | None,
    payload: str,
    stream: StreamName,
) -> TextSink | None:
    """Write ``payload`` to ``sink`` without corrupting Unicode output.

    Parameters
    ----------
    sink : TextSink | None
        Text stream to write to, or :data:`None`.
    payload : str
        Text to write.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the relayed child stream.

    Returns
    -------
    TextSink | None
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


__all__ = [
    "TERMINATE_GRACE_SECONDS",
    "granted_grace",
    "invoke_via_subprocess",
    "run_logged",
    "split_command",
    "subprocess_runner",
    "write_to_sink",
]
