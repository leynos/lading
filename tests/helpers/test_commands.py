"""Run test-fixture commands through cuprum under a test-only catalogue.

Test fixtures start real programs -- ``git``, ``make``, the interpreter running
the suite -- that are deliberately *not* in lading's production catalogue.
Registering them here, in a test-only catalogue, keeps fixture setup on the
same cuprum boundary production uses without widening ``LADING_CATALOGUE``: an
interpreter, ``make``, and a shell are never authorised for lading itself.

The runner mirrors the production adapter's contract at the level fixtures
need: a supplied ``cwd`` and environment, captured text streams, and a
non-zero exit returned as data rather than raised. A fixture that must fail
loudly checks the exit code itself and raises its own domain error, so the
helper stays a thin, honest wrapper.
"""

import asyncio
import collections.abc as cabc
import contextlib
import os
import shutil
import sys
from pathlib import Path

from cuprum import (
    CapturedResult,
    CommandResult,
    ExecutionContext,
    Program,
    ProgramCatalogue,
    ProjectSettings,
    RunningCommand,
    RunOutputOptions,
    scoped,
    sh,
)
from cuprum.context import EnvMode

#: How long a fixture command may run before the test fails rather than hangs.
DEFAULT_TIMEOUT_SECONDS = 120.0


def _resolved(program: str, env: dict[str, str], cwd: str | Path | None) -> Program:
    """Bind the executable using the child's search path and working directory."""
    directory = Path.cwd() if cwd is None else Path(cwd).absolute()
    search = os.pathsep.join(str(directory / part) for part in os.get_exec_path(env))
    candidate = str(directory / program) if Path(program).name != program else program
    found = shutil.which(candidate, path=search)
    assert found is not None, f"fixture needs {program!r} on PATH"
    return Program(found)


def _catalogue(*programs: Program) -> ProgramCatalogue:
    """Return a single-project test catalogue admitting ``programs``."""
    return ProgramCatalogue(
        projects=(
            ProjectSettings(
                name="lading-test-fixtures",
                programs=programs,
                documentation_locations=("docs/developers-guide.md",),
                noise_rules=(),
            ),
        )
    )


async def _wait_for_marker(
    ready: Path, settled: asyncio.Task[CommandResult], timeout: float
) -> None:
    """Fail promptly if a probe exits before the handshake."""
    async with asyncio.timeout(timeout):
        while not ready.exists():
            if settled.done():
                result = settled.result().require_captured()
                message = (
                    f"probe exited before readiness ({result.exit_code}): "
                    f"{result.stderr}"
                )
                raise AssertionError(message)
            await asyncio.sleep(0.01)


@contextlib.asynccontextmanager
async def ready_python(
    args: tuple[str, ...], *, ready: Path, cwd: Path | None = None, timeout: float = 30
) -> cabc.AsyncGenerator[RunningCommand]:
    """Own a Python probe until its caller finishes inspecting it.

    Parameters
    ----------
    args : tuple[str, ...]
        Interpreter arguments preceding the readiness marker. The probe must
        create the file named by its final argument when ready.
    ready : Path
        Fresh absolute marker path in the test's temporary directory.
    cwd : Path | None
        Child working directory, defaulting to the current directory.
    timeout : float
        Seconds allowed after spawn before readiness raises ``TimeoutError``.

    Yields
    ------
    RunningCommand
        The owned child after the marker appears.

    Notes
    -----
    A stale marker or premature exit raises an assertion failure.
    """
    assert not ready.exists(), f"stale readiness marker {ready}"
    program = Program(sys.executable)
    catalogue = _catalogue(program)
    with scoped(catalogue=catalogue):
        command = sh.make(program, catalogue=catalogue)(*args, str(ready))
        context = ExecutionContext(cwd=cwd, cancel_grace=0.5)
        async with await command.start(context=context) as child:
            # Race the marker against settlement so a failed import is reported
            # immediately, even when the probe has produced no output.
            settled = asyncio.create_task(child.wait())
            try:
                await _wait_for_marker(ready, settled, timeout)
                yield child
            finally:
                await child.kill()
                await settled


def run(
    command: cabc.Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    timeout: float | None = DEFAULT_TIMEOUT_SECONDS,
) -> CapturedResult:
    """Run ``command`` through cuprum and return its captured native result.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments. The program is resolved to an absolute path so
        the child needs no ``PATH`` lookup.
    cwd : str | Path | None
        Working directory for the child.
    env : cabc.Mapping[str, str] | None
        Exact child environment when supplied; :data:`None` inherits the
        parent's current environment snapshot.
    timeout : float | None
        Deadline for the whole invocation, or :data:`None` for none.

    Returns
    -------
    CapturedResult
        Native Cuprum result carrying exit status and separate text streams.

    Examples
    --------
    >>> outcome = run(["git", "--version"])
    >>> outcome.exit_code
    0
    >>> outcome.ok
    True
    """
    child_env = dict(os.environ) if env is None else dict(env)
    program = _resolved(command[0], child_env, cwd)
    catalogue = _catalogue(program)
    args = tuple(command[1:])
    with scoped(catalogue=catalogue):
        return (
            sh
            .make(program, catalogue=catalogue)(*args)
            .run_sync(
                output=RunOutputOptions(capture=True),
                timeout=timeout,
                context=ExecutionContext(
                    cwd=cwd, env=child_env, env_mode=EnvMode.REPLACE
                ),
            )
            .require_captured()
        )


def run_checked(
    command: cabc.Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    timeout: float | None = DEFAULT_TIMEOUT_SECONDS,
) -> CapturedResult:
    """Run a setup command and fail the fixture when its exit is non-zero.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments, as for :func:`run`.
    cwd : str | Path | None
        Working directory for the child.
    env : cabc.Mapping[str, str] | None
        Exact child environment when supplied, or :data:`None` to inherit.
    timeout : float | None
        Deadline for the whole invocation, or :data:`None` for none.

    Returns
    -------
    CapturedResult
        The successful command's captured native result.

    Raises
    ------
    RuntimeError
        If the command exits with a non-zero status.
    """
    result = run(command, cwd=cwd, env=env, timeout=timeout)
    if not result.ok:
        rendered = " ".join(str(part) for part in command)
        detail = (result.stderr or result.stdout).strip()
        message = (
            f"fixture command {rendered!r} failed with exit code {result.exit_code}"
        )
        if detail:
            message = f"{message}:\n{detail}"
        raise RuntimeError(message)
    return result


def python_command(*args: str) -> tuple[str, ...]:
    """Return a command vector running the suite's interpreter with ``args``.

    Returns
    -------
    tuple[str, ...]
        ``(sys.executable, *args)``, so the child runs the same interpreter
        and environment as the suite.
    """
    return (sys.executable, *args)


__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "python_command",
    "ready_python",
    "run",
    "run_checked",
]
