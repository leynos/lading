"""Failures attributed to one command execution.

All of them name the program that failed and derive from
:class:`lading.exceptions.LadingError`, so a caller can catch the base class and
report the failure through the same boundary as any other lading error. Each
subclass adds the evidence that explains its own failure: the underlying spawn
reason, the expired deadline, or the exit status observed while output pipes
stayed open.

Examples
--------
>>> str(CommandTimeoutError("git", 60.0))
"Command 'git' exceeded its 60s deadline and was terminated"
>>> CommandSpawnError("git", FileNotFoundError("missing")).program
'git'
"""

import typing as typ

from lading.exceptions import LadingError

# Cleanup taking less than a twentieth of a second is noise in a diagnostic;
# reporting it would make every timeout message depend on scheduler timing.
_REPORTABLE_TERMINATION_SECONDS: float = 0.05


class CommandError(LadingError):
    """Base for a failure attributable to one command execution.

    Attributes
    ----------
    program : str
        Program whose invocation failed.
    """

    def __init__(self, program: str, message: str) -> None:
        """Capture the failing program and its complete message."""
        self.program = program
        super().__init__(message)


class _CausedCommandError(CommandError):
    """Base for a failure explained by an underlying cause and an action.

    The two subclasses differ only in the verb that names what failed --
    ``execute`` for a launch that could not start the program, ``prepare`` for
    a policy that refused to. The verb belongs to the class rather than to the
    call, so each subclass states it once and the shared reason and message
    shape live here.

    Attributes
    ----------
    program : str
        Program whose invocation failed.
    reason : BaseException
        The underlying failure.
    """

    _ACTION: typ.ClassVar[str]

    def __init__(self, program: str, reason: BaseException) -> None:
        """Capture the failed program and the underlying cause."""
        self.reason = reason
        super().__init__(program, f"Failed to {self._ACTION} {program!r}: {reason}")


class CommandSpawnError(_CausedCommandError):
    """Raised when a command cannot be spawned.

    Attributes
    ----------
    program : str
        Program that could not be started.
    reason : BaseException
        The underlying failure raised while spawning.
    """

    _ACTION = "execute"


class CommandPreparationError(_CausedCommandError):
    """Raised when a command is refused before it is spawned.

    A catalogue rejection, a scope denial, a failed executable resolver, and an
    enclosing executable binding all report here. They are deliberately not
    :class:`CommandSpawnError`: a caller that treats a spawn failure as a
    missing binary -- ``lading.workspace.metadata`` turns one naming ``cargo``
    into ``CargoExecutableNotFoundError`` -- would otherwise report a policy
    decision as an absent tool.

    Attributes
    ----------
    program : str
        Program that was refused.
    reason : BaseException
        The preparation failure that caused the refusal.
    """

    _ACTION = "prepare"


class CommandTimeoutError(CommandError):
    """Raised when a command exceeds its deadline and is terminated.

    Attributes
    ----------
    program : str
        Program that outlived its deadline.
    timeout : float
        The deadline, in seconds, that expired.
    termination_seconds : float
        Time spent terminating and reaping the child after the deadline
        expired. Cleanup happens after the deadline by design, so this is
        reported separately instead of being folded into ``timeout``.
    """

    def __init__(
        self, program: str, timeout: float, *, termination_seconds: float = 0.0
    ) -> None:
        """Capture the timed-out program, its deadline, and its termination."""
        self.timeout = timeout
        self.termination_seconds = termination_seconds
        message = (
            f"Command {program!r} exceeded its {timeout:g}s deadline and was terminated"
        )
        if termination_seconds >= _REPORTABLE_TERMINATION_SECONDS:
            message += f" after {termination_seconds:.2f}s of cleanup"
        super().__init__(program, message)


class CommandDrainError(CommandError):
    """Raised when a finished command's output pipes never closed.

    The exit status was observed, but a descendant process still holds stdout
    or stderr, so the captured output cannot be completed within the drain
    bound.

    Attributes
    ----------
    program : str
        Program whose output pipes stayed open.
    exit_code : int
        Exit status it reported before the drain bound expired.
    """

    def __init__(self, program: str, exit_code: int) -> None:
        """Capture the program and the exit status it reported."""
        self.exit_code = exit_code
        super().__init__(
            program,
            f"Command {program!r} exited with status {exit_code} but its output "
            "pipes did not close; a child process may still hold them",
        )


__all__ = [
    "CommandDrainError",
    "CommandError",
    "CommandPreparationError",
    "CommandSpawnError",
    "CommandTimeoutError",
]
