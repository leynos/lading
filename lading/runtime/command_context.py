"""The execution context shared by the runtime adapter modules.

Keeping it in its own module lets the failing, redacting, and echo modules
import it without importing the runner that owns the spawn call, which would be
circular. It is the frozen, widened view of one caller's invocation: the
environment as the caller gave it, the stream controls already resolved, and
the secrets to hide from the mirror.
"""

import collections.abc as cabc
import dataclasses as dc
from pathlib import Path


@dc.dataclass(frozen=True, slots=True)
class CommandContext:
    """Execution context for one command invocation.

    Attributes
    ----------
    cwd : Path | None
        Working directory for the child, or :data:`None` for the caller's own.
    env : cabc.Mapping[str, object] | None
        Environment overrides. Non-string values become ``str()`` at the
        boundary; :data:`None` inherits the parent environment with the C
        locale pinned, and a supplied mapping (including ``{}``) replaces it.
    stdin_data : str | None
        Optional standard input payload. :data:`None` inherits the parent's
        standard input; an empty string supplies empty input and closes the
        stream.
    echo_stdout : bool
        Whether captured stdout is mirrored while it is captured.
    echo_stderr : bool
        Whether captured stderr is mirrored while it is captured.
    timeout : float | None
        Deadline in seconds for the whole invocation, or :data:`None`.
    max_capture_chars : int | None
        Maximum characters retained per captured stream, or :data:`None` for
        no limit.
    secrets : tuple[str, ...]
        Exact values to hide from the mirror, the logged invocation, and spawn
        errors. Captured output stays raw.
    """

    cwd: Path | None = None
    env: cabc.Mapping[str, object] | None = None
    stdin_data: str | None = None
    echo_stdout: bool = True
    echo_stderr: bool = True
    timeout: float | None = None
    max_capture_chars: int | None = None
    secrets: tuple[str, ...] = ()


__all__ = ["CommandContext"]
