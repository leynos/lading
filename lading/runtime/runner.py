"""Ports for runtime dependencies used by command workflows."""

import collections.abc as cabc
import dataclasses as dc
import math
import typing as typ
from pathlib import Path


@dc.dataclass(frozen=True, slots=True)
class CaptureControls:
    """Stream and deadline controls for one captured invocation.

    A caller passes these when it must sanitize a command's diagnostics before
    they are shown, or when the invocation reaches the network and must not be
    allowed to hang. The defaults reproduce the historical behaviour: mirror
    both streams and wait indefinitely.

    Attributes
    ----------
    echo_stdout : bool
        Whether captured stdout is mirrored while it is captured.
    echo_stderr : bool
        Whether captured stderr is mirrored while it is captured. The text is
        returned to the caller either way.
    timeout : float | None
        Deadline in seconds for the *execution*: delivering stdin, waiting for
        the child, and draining its output. :data:`None` waits indefinitely.
        Termination happens after this deadline, not inside it, and is bounded
        separately — see the note below.
    max_capture_chars : int | None
        Maximum characters retained per captured stream, or :data:`None` for
        no limit. A chatty child is truncated once the cap is reached; the
        relay still drains the pipe so the child cannot block on it.

    Notes
    -----
    When ``timeout`` expires the runner still has to stop the child, and that
    cleanup cannot be bounded by a deadline that has already passed. The
    caller therefore waits for the execution deadline **plus** the termination
    it triggers:

    * the grace between ``SIGTERM`` and ``SIGKILL`` is
      ``min(TERMINATE_GRACE_SECONDS, max(timeout / 5, 0.1))``, so a short
      deadline does not acquire a long cleanup;
    * polling the child and reaping it add a small, scheduler-dependent
      amount on top of that grace, so the total is bounded but not exact;
    * :class:`~lading.runtime.command_errors.CommandTimeoutError` reports the
      measured cleanup as ``termination_seconds`` rather than folding it into
      the configured deadline.

    A caller sizing an outer timeout must therefore allow for the grace as
    well as the deadline. Untimed invocations have no termination path and
    keep their unbounded behaviour.
    """

    echo_stdout: bool = True
    echo_stderr: bool = True
    timeout: float | None = None
    max_capture_chars: int | None = None

    def __post_init__(self) -> None:
        """Reject controls that could never work.

        Raises
        ------
        ValueError
            If ``timeout`` is not positive or ``max_capture_chars`` is
            negative. Both would otherwise be silently reinterpreted: a
            non-positive deadline expires at once, and a negative cap would
            disable capture while looking like a limit.
        """
        message = _control_error(self.timeout, self.max_capture_chars)
        if message is not None:
            raise ValueError(message)


def _is_usable_timeout(timeout: float | None) -> bool:
    """Return whether ``timeout`` expresses a deadline that can expire.

    A NaN never compares true against a remaining-time bound, so it would
    disable the deadline instead of expressing one.

    Returns
    -------
    bool
        Whether ``timeout`` is absent or a finite positive number.
    """
    return timeout is None or (math.isfinite(timeout) and timeout > 0)


def _is_usable_capture_cap(max_capture_chars: int | None) -> bool:
    """Return whether ``max_capture_chars`` can bound a capture sensibly.

    Returns
    -------
    bool
        Whether the cap is absent or non-negative.
    """
    return max_capture_chars is None or max_capture_chars >= 0


def _control_error(timeout: float | None, max_capture_chars: int | None) -> str | None:
    """Return why a capture control could never work, or :data:`None` if it can.

    Parameters
    ----------
    timeout : float | None
        Configured deadline.
    max_capture_chars : int | None
        Configured per-stream capture cap.

    Returns
    -------
    str | None
        A message naming the first unusable control, in declaration order, or
        :data:`None` when both are usable.
    """
    if not _is_usable_timeout(timeout):
        return f"timeout must be a finite positive number, received {timeout!r}"
    if not _is_usable_capture_cap(max_capture_chars):
        return f"max_capture_chars must be non-negative, received {max_capture_chars!r}"
    return None


def coerce_text(value: str | bytes) -> str:
    """Normalize process output to text.

    Parameters
    ----------
    value : str | bytes
        Process output to normalize, as returned by a subprocess call.

    Returns
    -------
    str
        ``value`` unchanged when already ``str``, otherwise its UTF-8
        decoding with undecodable bytes replaced.

    Examples
    --------
    >>> coerce_text("already text")
    'already text'
    >>> coerce_text("café".encode())
    'café'
    """
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


class CommandRunner(typ.Protocol):
    """Protocol describing a callable used to execute shell commands."""

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Execute ``command`` through ``CommandRunner.__call__``.

        Parameters
        ----------
        command:
            Command and arguments to run.
        cwd:
            Working directory for the invocation, or :data:`None` to use the
            current process working directory.
        env:
            Environment overrides for the invocation, or :data:`None` to inherit
            the current process environment.
        controls:
            Optional stream, capture and deadline controls. ``echo_stdout``
            and ``echo_stderr`` select which streams are mirrored while they
            are captured, ``max_capture_chars`` bounds the capture, and
            ``timeout`` is a deadline for the whole invocation that an
            implementation enforces by terminating and reaping the child before
            reporting the failure. :data:`None` mirrors both streams, keeps
            every captured character, and waits indefinitely.

        Returns
        -------
        tuple[int, str, str]
            Exit code, decoded stdout, and decoded stderr.

        Raises
        ------
        Exception
            Implementations may raise runner-specific exceptions when a command
            cannot be prepared, spawned, times out, or is routed.
        """
