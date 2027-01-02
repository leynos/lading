"""Run the configured formatter over an adopted workspace README.

Rewriting relative links lengthens lines, so an adopted README can break the
repository's Markdown rules. The formatter runs on a temporary copy during bump
preparation, never on the crate's README, so a dry run writes nothing and a
failure rejects the plan before any write.
"""

import dataclasses as dc
import logging
import os
import tempfile
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_temp import (
    require_outside_workspace,
    select_temp_parent,
)
from lading.commands.bump_readme import ReadmeTranspositionError
from lading.runtime import CaptureControls, CommandError

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    import collections.abc as cabc
    import contextlib

    from lading.runtime import CommandRunner

__all__ = ["FORMAT_TIMEOUT_SECONDS", "ReadmeFormatError", "ReadmeFormatter"]

_log = logging.getLogger(__name__)

#: Deadline for one formatter run, so a formatter that waits for input cannot
#: stall the bump.
FORMAT_TIMEOUT_SECONDS: typ.Final[float] = 60.0

#: A formatter edits the file in place, so its streams only feed diagnostics.
_CONTROLS: typ.Final[CaptureControls] = CaptureControls(
    echo_stdout=False,
    echo_stderr=False,
    timeout=FORMAT_TIMEOUT_SECONDS,
    max_capture_chars=16_384,
)


class ReadmeFormatError(ReadmeTranspositionError):
    """Raised when the configured formatter cannot format an adopted README."""


@dc.dataclass(frozen=True, slots=True)
class ReadmeFormatter:
    r"""Format adopted README text with the configured command.

    Attributes
    ----------
    command : tuple[str, ...]
        Program and arguments; the temporary file's path is appended.
    workspace_root : Path
        Working directory for the formatter.
    runner : CommandRunner
        Port that executes the command without a shell.
    environ : collections.abc.Mapping[str, str]
        Environment that names the temporary directory; ``os.environ`` unless
        given.
    temporary_directory : collections.abc.Callable[..., ContextManager[str]]
        Factory of the scratch directory; ``tempfile.TemporaryDirectory``
        unless given.

    Examples
    --------
    >>> def unchanged(command, **_kwargs):
    ...     return 0, "", ""
    >>> formatter = ReadmeFormatter(("formatter",), Path("."), unchanged)
    >>> formatter.format("# Title\n", crate_name="alpha")
    '# Title\n'
    """

    command: tuple[str, ...]
    workspace_root: Path
    runner: CommandRunner
    environ: cabc.Mapping[str, str] = dc.field(default_factory=lambda: os.environ)
    temporary_directory: cabc.Callable[..., contextlib.AbstractContextManager[str]] = (
        tempfile.TemporaryDirectory
    )

    def format(self, content: str, *, crate_name: str) -> str:
        """Return ``content`` as the configured formatter leaves it.

        Parameters
        ----------
        content : str
            The adopted README text after link rewriting.
        crate_name : str
            Adopting crate, named in diagnostics.

        Returns
        -------
        str
            The formatted text.

        Raises
        ------
        ReadmeFormatError
            If the formatter cannot be run, exits non-zero, or leaves no
            readable UTF-8 file behind.
        BumpPreflightError
            If no writable temporary directory lies outside the workspace.
        """  # ruff: ignore[extraneous-docstring-exception] -- from bump_cargo_temp
        _log.debug("Formatting adopted README for crate %r", crate_name)
        failure = (
            f"README formatter {self.command[0]!r} failed for crate {crate_name!r}"
        )
        try:
            # ``TMPDIR`` may point into the checkout; the copy must not.
            parent = select_temp_parent(self.workspace_root, self.environ)
            with self.temporary_directory(
                prefix="lading-readme-", dir=parent
            ) as scratch:
                require_outside_workspace(Path(scratch), self.workspace_root)
                candidate = Path(scratch, "README.md")
                candidate.write_text(content, encoding="utf-8", newline="")
                exit_code, stdout, stderr = self.runner(
                    (*self.command, str(candidate)),
                    cwd=self.workspace_root,
                    controls=_CONTROLS,
                )
                if exit_code != 0:
                    detail = stderr.strip() or stdout.strip() or "no output"
                    message = f"{failure} with exit code {exit_code}: {detail}"
                    raise ReadmeFormatError(message)
                return candidate.read_text(encoding="utf-8")
        except (CommandError, OSError, UnicodeDecodeError) as exc:
            message = f"{failure}: {exc}"
            raise ReadmeFormatError(message) from exc
