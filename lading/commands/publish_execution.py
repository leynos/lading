"""Execute publish commands through the project's subprocess boundary.

Two concerns live here, both used by :mod:`lading.commands.publish_pipeline`:

* :func:`invoke` runs a command through the production subprocess runner
  and maps spawn and argument failures onto
  :class:`~lading.commands.publish_errors.PublishPreflightError`, so the
  publish workflow reports them through its own error boundary.
* :func:`_run_timed_cargo` runs one per-crate cargo invocation (a
  :class:`_CargoInvocation`), times it with an injectable clock, records the
  duration under :data:`CARGO_DURATION_METRIC` whatever the outcome, and
  returns a :class:`_TimedCargoResult` carrying the exit code, captured
  streams, and elapsed seconds. The pipeline uses the elapsed time for its
  per-crate progress lines.
"""

import collections.abc as cabc
import dataclasses as dc
import time
import typing as typ
from pathlib import Path

from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_metrics import (
    CARGO_DURATION_METRIC as CARGO_DURATION_METRIC,
)
from lading.commands.publish_metrics import PublishMetrics
from lading.runtime import (
    CaptureControls,
    CommandDrainError,
    CommandPreparationError,
    CommandSpawnError,
    CommandTimeoutError,
)
from lading.runtime.redacting_runner import redacting_runner
from lading.runtime.subprocess_runner import (
    subprocess_runner as _default_subprocess_runner,
)

if typ.TYPE_CHECKING:
    from lading.runtime import CommandRunner
    from lading.runtime.redacting_runner import CargoCredentialHomes
    from lading.utils.secret_scope import SecretScope


def _publish_error(message: str) -> PublishPreflightError:
    """Return a PublishPreflightError carrying ``message``."""
    return PublishPreflightError(message)


def _map_errors(runner: CommandRunner) -> CommandRunner:
    """Wrap ``runner`` so spawn, argument and deadline failures are publish errors."""

    def invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Execute ``command`` and return the exit status and decoded streams."""
        try:
            return runner(command, cwd=cwd, env=env, controls=controls)
        except ValueError as exc:
            raise _publish_error(str(exc)) from exc
        except (
            CommandDrainError,
            CommandPreparationError,
            CommandSpawnError,
            CommandTimeoutError,
        ) as exc:
            raise _publish_error(str(exc)) from exc

    return invoke


def invoke(
    command: cabc.Sequence[str],
    *,
    cwd: Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    controls: CaptureControls | None = None,
) -> tuple[int, str, str]:
    """Execute ``command`` and return the exit status and decoded streams."""
    return _map_errors(_default_subprocess_runner)(
        command, cwd=cwd, env=env, controls=controls
    )


def redacting_invoke(
    scope: SecretScope, *, cargo_home: CargoCredentialHomes | Path | None = None
) -> CommandRunner:
    """Return the default publish runner with ``scope``'s secrets hidden.

    Returns
    -------
    CommandRunner
        Behaves like :func:`invoke`, with the same error mapping. The
        scope's secrets (and registry tokens a call brings) are hidden from
        what it relays to the console and logs. The captured stdout and
        stderr it returns are raw, exactly as the child wrote them, because
        lading parses them. The caller supplies :meth:`SecretScope.redact`
        to any formatter that displays the captured streams.
    """
    return _map_errors(redacting_runner(scope, cargo_home=cargo_home))


@dc.dataclass(frozen=True, slots=True)
class _TimedCargoResult:
    """Outcome of one per-crate cargo invocation, with its elapsed time."""

    exit_code: int
    stdout: str
    stderr: str
    elapsed_seconds: float

    @property
    def streams(self) -> tuple[str, str]:
        """The ``(stdout, stderr)`` pair for failure-message formatting."""
        return self.stdout, self.stderr


@dc.dataclass(frozen=True, slots=True)
class _CargoInvocation:
    """One per-crate cargo command, where it runs, and the crate it serves."""

    command: tuple[str, ...]
    cwd: Path
    crate_name: str

    @property
    def subcommand(self) -> str:
        """The cargo subcommand (``package`` or ``publish``) being run."""
        return self.command[1]


def _run_timed_cargo(
    invocation: _CargoInvocation,
    *,
    runner: CommandRunner,
    clock: cabc.Callable[[], float] = time.perf_counter,
    sink: PublishMetrics,
) -> _TimedCargoResult:
    """Run ``invocation`` and time it.

    The elapsed time is recorded under :data:`CARGO_DURATION_METRIC` whatever
    the outcome, including a runner that raises, so a failed verify build is
    attributable as well as a slow successful one.

    Returns
    -------
    _TimedCargoResult
        Exit code, captured streams, and elapsed seconds of the invocation.
    """
    started_at = clock()
    try:
        exit_code, stdout, stderr = runner(
            invocation.command, cwd=invocation.cwd, env=None
        )
    finally:
        elapsed = clock() - started_at
        sink.observe_cargo(invocation.subcommand, invocation.crate_name, elapsed)
    return _TimedCargoResult(exit_code, stdout, stderr, elapsed)


def discovery_runner(
    scope: SecretScope | None,
    cargo_home: CargoCredentialHomes | Path | None,
    override: CommandRunner | None,
) -> CommandRunner | None:
    """Return the runner for workspace discovery, only when digests are expected.

    Without digests discovery keeps its ambient runner, so behaviour is as
    before. For checked runs the default runner redacts its relayed output
    and discovers credentials. A supplied override is used unchanged and
    owns both output handling and credential discovery.
    ``scope`` is the run's open secret scope, which that runner extends with
    the tokens each command brings.

    Parameters
    ----------
    scope : SecretScope | None
        A checked scope enables guarded discovery.
    cargo_home : CargoCredentialHomes | Path | None
        Credential lookup locations for the default runner.
    override : CommandRunner | None
        A supplied runner owns discovery behaviour during checked publication.

    Returns
    -------
    CommandRunner | None
        The runner to install around discovery, or ``None`` for the ambient one.
    """
    if scope is not None:
        return (
            override
            if override is not None
            else redacting_runner(scope, cargo_home=cargo_home)
        )
    return None


def command_runner(
    scope: SecretScope | None,
    cargo_home: CargoCredentialHomes | Path | None,
    override: CommandRunner | None,
) -> CommandRunner:
    """Return the injected runner, or the default one.

    With digests expected (``scope`` is the run's open secret scope) the
    default runner hides the caller's registry tokens from subprocess output,
    so a programmatic caller gets the same protection as the command line.

    Parameters
    ----------
    scope : SecretScope | None
        A checked scope enables redaction in the default runner.
    cargo_home : CargoCredentialHomes | Path | None
        Credential lookup locations for the default runner.
    override : CommandRunner | None
        A supplied runner takes precedence and owns its output handling.

    Returns
    -------
    CommandRunner
        The runner for this publish.
    """
    if override is not None:
        return override
    if scope is None:
        return invoke
    return redacting_invoke(scope, cargo_home=cargo_home)


__all__ = [
    "CARGO_DURATION_METRIC",
    "_CargoInvocation",
    "_TimedCargoResult",
    "_run_timed_cargo",
    "invoke",
    "redacting_invoke",
]
