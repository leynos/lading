"""Deadline enforcement and output draining for subprocess invocations.

A deadline covers the whole invocation: delivering stdin, waiting for the
child, and draining the relay threads that copy its pipes. The deadline is
enforced by a timer rather than by a timed ``wait`` so it also bounds a blocked
stdin write, which a child that never reads a full pipe would otherwise hold
open indefinitely.

Two failures are distinguished. :class:`CommandTimeoutError` means the deadline
expired and the child was terminated. :class:`CommandDrainError` means the child
exited on its own but a descendant still holds a pipe after the bounded join,
so the captured output is incomplete even though no deadline expired.

Examples
--------
>>> from lading.runtime.deadline import CommandTimeoutError
>>> str(CommandTimeoutError("git", 60.0))
"Command 'git' exceeded its 60s deadline and was terminated"
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import os
import signal
import subprocess
import threading
import time
import typing as typ

from lading.runtime.command_errors import CommandDrainError, CommandTimeoutError

# Grace between a polite terminate and a kill when a deadline expires, so a
# timed-out invocation does not turn into an unbounded wait of its own.
TERMINATE_GRACE_SECONDS: typ.Final[float] = 2.0
# Interval between process-group liveness polls while a deadline expires.
_GROUP_POLL_SECONDS: typ.Final[float] = 0.05


def _has_finished(process: subprocess.Popen[bytes]) -> bool:
    """Return whether ``process`` has already exited."""
    return process.poll() is not None


def _signal_group(process: subprocess.Popen[bytes], sig: int) -> None:
    """Send ``sig`` to ``process``'s process group, when it has its own."""
    if os.name != "posix":
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, sig)


def _probe_unreaped_exit(process: subprocess.Popen[bytes]) -> bool | None:
    """Look once for the child's exit, without blocking and without reaping it.

    Returns
    -------
    bool | None
        Whether the child has exited, or :data:`None` when something else has
        already reaped it and it can no longer be observed.
    """
    try:
        info = os.waitid(
            os.P_PID,
            process.pid,
            os.WEXITED | os.WNOWAIT | os.WNOHANG,
        )
    except ChildProcessError:
        return None
    return info is not None


def await_group_exit(process: subprocess.Popen[bytes], deadline: float) -> bool | None:
    """Observe ``process`` until it exits or ``deadline`` passes, unreaped.

    ``WNOWAIT`` reports the exit without reaping, which keeps the zombie's
    process-group ID reserved for a later group signal.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child to observe.
    deadline : float
        ``time.monotonic()`` value at which observation stops.

    Returns
    -------
    bool | None
        :data:`True` when the child exited and is still unreaped, so its group
        ID is reserved; :data:`False` when ``deadline`` passed first; and
        :data:`None` when the child could not be observed because something
        else had already reaped it, so no reservation may be assumed.
    """
    while time.monotonic() < deadline:
        observed = _probe_unreaped_exit(process)
        if observed is not False:
            return observed
        # Never sleep past the deadline: a later poll is wasted, and an exit
        # that lands during the overshoot would be reported as a timeout.
        time.sleep(min(_GROUP_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    # One last look: the child may have exited between the final poll and now,
    # and reporting a timeout for a child that met its budget would be wrong.
    return _probe_unreaped_exit(process)


def _observe_exit(process: subprocess.Popen[bytes], timeout: float) -> float:
    """Wait up to ``timeout`` for ``process`` to exit without reaping it.

    The child is left as a zombie when it exits, so its process-group ID stays
    reserved and a group signal cannot reach an unrelated process that reused
    the ID. Non-POSIX platforms have no group signalling, so a plain wait is
    enough there.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child to observe.
    timeout : float
        Seconds to wait for it to exit.

    Returns
    -------
    float
        Seconds spent waiting, so the caller can grant descendants whatever
        remains of the same grace.
    """
    started = time.monotonic()
    if os.name != "posix":
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=timeout)
        return time.monotonic() - started
    await_group_exit(process, started + timeout)
    return time.monotonic() - started


def terminate_and_reap(
    process: subprocess.Popen[bytes],
    *,
    isolate_group: bool = False,
    grace: float | None = None,
) -> None:
    """Terminate ``process``, escalating to a kill, and reap it.

    The caller owns the process and must not use it afterwards. This helper
    waits for the child, so it returns only once the child has been reaped.

    Parameters
    ----------
    process : subprocess.Popen[bytes]
        Child to terminate and reap.
    isolate_group : bool
        Whether the child was started in its own process group. When it was,
        the signal also reaches descendants that inherited its pipes, and the
        group is killed after the grace period even if the immediate child
        exited first. The child is observed but not reaped before that final
        signal, so its group ID cannot have been recycled.
    grace : float | None
        Seconds to allow between ``SIGTERM`` and ``SIGKILL``. ``None`` uses
        :data:`TERMINATE_GRACE_SECONDS`. A caller with its own deadline passes
        the time it has left, because cleanup happens after the deadline has
        already expired: a fresh grace there would make a short deadline
        always take at least that grace to report.
    """
    allowed = TERMINATE_GRACE_SECONDS if grace is None else max(0.0, grace)
    if not isolate_group:
        if _has_finished(process):
            return
        process.terminate()
        try:
            process.wait(timeout=allowed)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        return
    # An isolated group is signalled even when the child has already exited:
    # its descendants may still hold the pipes, and the group ID stays reserved
    # until the child is reaped below.
    _signal_group(process, signal.SIGTERM)
    spent = _observe_exit(process, allowed)
    # Descendants get the rest of the same grace to finish their own cleanup;
    # the leader exiting early must not shorten it for them.
    remaining = allowed - spent
    if remaining > 0:
        time.sleep(remaining)
    # Escalate unconditionally: a descendant may have ignored SIGTERM. The
    # child is still unreaped here, so its group ID stays reserved and the
    # signal cannot hit a recycled group.
    _signal_group(process, signal.SIGKILL)
    process.wait()


def drain_relay_threads(
    threads: cabc.Sequence[threading.Thread], *, budget: float | None
) -> bool:
    """Join ``threads``, returning whether every one finished.

    ``budget`` is the time left in the invocation's deadline, so draining can
    never extend a timed call past its own bound. A shared budget covers every
    thread, so two relays cannot add up to twice the wait. :data:`None` joins
    without a bound, preserving complete capture for an untimed call.

    Parameters
    ----------
    threads : cabc.Sequence[threading.Thread]
        Relay threads to join.
    budget : float | None
        Remaining seconds to spend on draining, or :data:`None` for no bound.

    Returns
    -------
    bool
        Whether every thread finished within its join budget.
    """
    if budget is None:
        for thread in threads:
            thread.join()
        return True
    deadline = time.monotonic() + max(0.0, budget)
    for thread in threads:
        thread.join(timeout=max(0.0, deadline - time.monotonic()))
    return not any(thread.is_alive() for thread in threads)


@dc.dataclass(frozen=True, slots=True)
class InvocationOutcome:
    """How an invocation ended, as far as its deadline and relays could tell.

    Build one only after the child has been waited for and the relays have been
    joined, so all three fields describe the same moment.

    Attributes
    ----------
    exit_code : int
        Exit status observed, or ``-1`` when the wait never returned.
    expired : bool
        Whether the deadline timer fired.
    drained : bool
        Whether stdin delivery and both output relays finished within the
        remaining budget.
    """

    exit_code: int
    expired: bool
    drained: bool


def raise_if_undrained(
    program: str,
    outcome: InvocationOutcome,
    *,
    timeout: float | None,
    termination_seconds: float = 0.0,
) -> None:
    """Raise the failure that matches why an invocation could not complete.

    Parameters
    ----------
    program : str
        Program that was invoked.
    outcome : InvocationOutcome
        Exit status observed, whether the deadline fired, and whether every
        relay thread finished.
    timeout : float | None
        Configured deadline, if any.
    termination_seconds : float
        Time spent terminating and reaping the child after the deadline
        expired. The invocation's deadline bounds delivery and waiting, not the
        cleanup that follows it, so that time is reported separately rather
        than passed off as part of the deadline.

    Raises
    ------
    CommandTimeoutError
        If the deadline expired.
    CommandDrainError
        If the child finished but its output pipes did not close.
    """
    if outcome.expired:
        raise CommandTimeoutError(
            program,
            timeout if timeout is not None else 0.0,
            termination_seconds=termination_seconds,
        )
    if not outcome.drained:
        raise CommandDrainError(program, outcome.exit_code)


__all__ = [
    "TERMINATE_GRACE_SECONDS",
    "InvocationOutcome",
    "await_group_exit",
    "drain_relay_threads",
    "raise_if_undrained",
    "terminate_and_reap",
]
