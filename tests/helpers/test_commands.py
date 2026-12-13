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

import collections.abc as cabc
import os
import shutil
import sys
from functools import cache
from pathlib import Path

from cuprum import (
    ExecutionContext,
    Program,
    ProgramCatalogue,
    ProjectSettings,
    RunOutputOptions,
    scoped,
    sh,
)
from cuprum.context import EnvMode

#: How long a fixture command may run before the test fails rather than hangs.
DEFAULT_TIMEOUT_SECONDS = 120.0


@cache
def _resolved(program: str) -> Program:
    """Return ``program`` as an absolute-path ``Program``, or fail loudly."""
    found = shutil.which(program)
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


def run(
    command: cabc.Sequence[str],
    *,
    cwd: str | Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    timeout: float | None = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[int, str, str]:
    """Run ``command`` through cuprum and return its exit status and streams.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Program and arguments. The program is resolved to an absolute path so
        the child needs no ``PATH`` lookup.
    cwd : str | Path | None
        Working directory for the child.
    env : cabc.Mapping[str, str] | None
        Exact child environment; :data:`None` inherits the parent's, with
        ``PATH`` preserved so the child can still find its own tools.
    timeout : float | None
        Deadline for the whole invocation, or :data:`None` for none.

    Returns
    -------
    tuple[int, str, str]
        Exit code, captured stdout, and captured stderr.

    Examples
    --------
    >>> exit_code, out, _ = run(["git", "--version"])
    >>> exit_code
    0
    """
    program = _resolved(command[0])
    catalogue = _catalogue(program)
    args = tuple(command[1:])
    child_env = dict(os.environ) if env is None else dict(env)
    with scoped(catalogue=catalogue):
        result = (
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
    return result.exit_code, result.stdout, result.stderr


def python_command(*args: str) -> tuple[str, ...]:
    """Return a command vector running the suite's interpreter with ``args``.

    Returns
    -------
    tuple[str, ...]
        ``(sys.executable, *args)``, so the child runs the same interpreter
        and environment as the suite.
    """
    return (sys.executable, *args)


__all__ = ["DEFAULT_TIMEOUT_SECONDS", "python_command", "run"]
