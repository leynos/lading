"""The execution context shared by the subprocess runtime modules.

Keeping it in its own module lets the waiting and draining machinery import the
context without importing the runner that owns it, which would be circular.
"""

import collections.abc as cabc
import dataclasses as dc
from pathlib import Path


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


__all__ = ["SubprocessContext"]
