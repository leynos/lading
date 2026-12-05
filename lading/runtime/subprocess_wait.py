"""Waiting, terminating, and draining one subprocess invocation.

The invocation's deadline bounds execution: delivering stdin, waiting for the
child, and draining its output. Stopping a child that overran that deadline
cannot itself be bounded by it, so cleanup is a separate, measured phase.

Two invariants keep the group handling safe. A timed POSIX invocation is
observed with ``waitid(WNOWAIT)`` and left unreaped, so its process-group ID
stays reserved until the drain has finished; and a group is signalled only
while that reservation holds, because after the leader is reaped the ID may
belong to an unrelated group that no userspace call can distinguish.
"""

import dataclasses as dc
import logging
import os
import signal
import subprocess
import threading
import time
import typing as typ

from lading.runtime.deadline import (
    TERMINATE_GRACE_SECONDS,
    InvocationOutcome,
    await_group_exit,
    drain_relay_threads,
    raise_if_undrained,
    terminate_and_reap,
)

from .stream_relay import format_thread_name as _format_thread_name

if typ.TYPE_CHECKING:
    from .subprocess_types import SubprocessContext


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


_LOGGER = logging.getLogger(__name__)


def remaining(deadline: float | None) -> float | None:
    """Return the seconds left before ``deadline``, or ``None`` when unbounded."""
    return None if deadline is None else max(0.0, deadline - time.monotonic())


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


def _reaped_outcome(
    process: subprocess.Popen[bytes], *, expired: bool, termination_seconds: float = 0.0
) -> _WaitOutcome:
    """Return the outcome of a wait that has already reaped the child.

    Returns
    -------
    _WaitOutcome
        The reaped child's status and the cost of any termination.
    """
    return _WaitOutcome(
        exit_code=process.returncode if process.returncode is not None else -1,
        expired=expired,
        termination_seconds=termination_seconds,
    )


def _terminate_then_report(
    process: subprocess.Popen[bytes], context: SubprocessContext, *, isolates: bool
) -> _WaitOutcome:
    """Terminate an expired invocation and report how long that took.

    Returns
    -------
    _WaitOutcome
        An expired outcome carrying the measured termination time.
    """
    started = time.monotonic()
    terminate_and_reap(process, isolate_group=isolates, grace=_granted_grace(context))
    return _reaped_outcome(
        process, expired=True, termination_seconds=time.monotonic() - started
    )


def _await_timed_group(
    process: subprocess.Popen[bytes], context: SubprocessContext, timeout: float
) -> _WaitOutcome:
    """Observe a timed, isolated invocation without reaping it.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child to observe.
    context : SubprocessContext
        The invocation's execution context.
    timeout : float
        The configured deadline, already known not to be :data:`None`.

    Returns
    -------
    _WaitOutcome
        The outcome; ``reaped`` is :data:`False` when the child exited on its
        own and its group ID is therefore still reserved.
    """
    observed = await_group_exit(process, time.monotonic() + timeout)
    if observed is None:
        # Something else reaped the child, so no group reservation can be
        # assumed; reap and record the status, without a later signal.
        process.wait()
        return _reaped_outcome(process, expired=False)
    if observed:
        # Exited, deliberately unreaped: the group ID stays reserved.
        return _WaitOutcome(exit_code=-1, expired=False, reaped=False)
    return _terminate_then_report(process, context, isolates=True)


def _wait_with_deadline(
    process: subprocess.Popen[bytes], context: SubprocessContext, timeout: float | None
) -> _WaitOutcome:
    """Wait for ``process``, terminating its group if the deadline expires.

    This thread owns termination, so the child and its process group are
    signalled and reaped exactly once, and only after that does the caller see
    the child reaped. A timer thread would race this wait for the child's exit
    and could signal a group ID the wait had already released.

    On POSIX a timed invocation is observed with ``WNOWAIT`` rather than
    reaped, so the group ID stays reserved until the drain has finished and the
    caller decides whether the group still needs a signal.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child to wait for.
    context : SubprocessContext
        The invocation's execution context.
    timeout : float | None
        Seconds left of the invocation's single deadline, which started before
        stdin encoding and writer startup. Passing the remainder rather than
        the configured value keeps the whole invocation inside one budget.

    Returns
    -------
    _WaitOutcome
        The exit status, whether the deadline expired, what termination cost,
        and whether the child still needs reaping.
    """
    isolates = _isolates_process_group(context)
    try:
        if isolates and timeout is not None:
            return _await_timed_group(process, context, timeout)
        return _WaitOutcome(process.wait(timeout=timeout), expired=False)
    except subprocess.TimeoutExpired:
        return _terminate_then_report(process, context, isolates=isolates)
    except BaseException:
        # A timed invocation runs in its own session, so the caller's terminal
        # signal never reached it. Release the child and its group first. This
        # covers an interrupt at any point above, including the observation
        # loop, which would otherwise leave the group running.
        if timeout is not None:
            terminate_and_reap(
                process, isolate_group=isolates, grace=_granted_grace(context)
            )
        raise


@dc.dataclass(slots=True)
class _DrainState:
    """Mutable drain progress for one invocation.

    Attributes
    ----------
    drained : bool
        Whether stdin delivery and both output relays finished in budget.
    interrupted : bool
        Whether an exception abandoned the drain, so cleanup must run before
        it propagates.
    """

    drained: bool = True
    interrupted: bool = False


@dc.dataclass(frozen=True, slots=True)
class _DrainRequest:
    """The threads one drain must join, and the budget it may spend."""

    threads: list[threading.Thread]
    writer: threading.Thread | None
    deadline: float | None
    state: _DrainState


def _drain_once(request: _DrainRequest) -> None:
    """Join the writer and relay threads within what is left of the deadline."""
    writer, deadline, state = request.writer, request.deadline, request.state
    if writer is not None:
        writer.join(timeout=remaining(deadline))
    state.drained = drain_relay_threads(request.threads, budget=remaining(deadline))
    # A writer still blocked after its share of the budget means stdin was not
    # delivered, so the invocation did not complete cleanly either.
    if writer is not None and writer.is_alive():
        state.drained = False


def _clean_up_after_drain(
    process: subprocess.Popen[bytes],
    context: SubprocessContext,
    outcome: _WaitOutcome,
    state: _DrainState,
) -> None:
    """Signal the group when the drain failed, then reap the child.

    The signal is sent only while the leader is unreaped, so its group ID is
    provably reserved for this invocation.
    """
    if not state.drained or state.interrupted:
        _kill_remaining_group(process, context, reserved=not outcome.reaped)
    if not outcome.reaped:
        # Reap last, after any group signal, so the ID stays reserved.
        process.wait()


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
    state = _DrainState()
    outcome = _WaitOutcome(exit_code=-1, expired=False)
    drain_started = 0.0
    try:
        outcome = _wait_with_deadline(process, context, remaining(deadline))
        drain_started = time.monotonic()
    finally:
        # Everything below spends only what is left of the deadline, so a
        # descendant holding a pipe cannot extend a timed call past its bound.
        try:
            _drain_once(
                _DrainRequest(
                    threads=threads,
                    writer=writer,
                    deadline=deadline,
                    state=state,
                )
            )
        except BaseException:
            # An interrupt during the drain leaves a timed invocation's group
            # running in its own session, where no terminal signal reaches it.
            state.interrupted = True
            raise
        finally:
            _clean_up_after_drain(process, context, outcome, state)
    exit_code = (
        process.returncode if process.returncode is not None else outcome.exit_code
    )
    # Cleanup runs after the deadline by design, so its cost is reported
    # beside the deadline rather than silently added to the caller's wait.
    drain_seconds = 0.0 if drain_started == 0.0 else time.monotonic() - drain_started
    raise_if_undrained(
        program,
        InvocationOutcome(
            exit_code=exit_code, expired=outcome.expired, drained=state.drained
        ),
        timeout=context.timeout,
        termination_seconds=(
            0.0 if not outcome.expired else outcome.termination_seconds + drain_seconds
        ),
    )
    return exit_code


__all__ = [
    "_DrainRequest",
    "_DrainState",
    "_WaitOutcome",
    "_drain_stdin_and_wait",
    "_granted_grace",
    "_isolates_process_group",
    "_kill_remaining_group",
    "remaining",
]
