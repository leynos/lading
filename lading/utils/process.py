"""Process execution helpers for :mod:`lading`.

This module is the canonical home for the small idioms shared by every command
that shells out to ``cargo`` or ``git`` and must report a failure to operators.
It covers three concerns:

* **Command rendering / logging** — :func:`format_command` and
  :func:`log_command_invocation` produce a stable, shell-style representation of
  a command for log output.
* **Failure-detail formatting** — :func:`command_detail`,
  :func:`append_detail`, and :func:`with_detail` collapse the
  ``(stderr or stdout).strip()`` idiom into one place (issue #102) so every
  call site renders the same operator-facing text.
* **Locale pinning** — :func:`c_locale_env` returns an environment with
  ``LC_ALL``, ``LANG``, and ``LANGUAGE`` forced to the C locale, so ``git`` and
  ``cargo`` emit untranslated diagnostics. Any caller that classifies a failure
  by matching English output depends on this;
  :mod:`lading.runtime.subprocess_runner` applies it centrally, because it is
  the single adapter that spawns processes.

The failure-detail helpers form a small layer:

* :func:`command_detail` picks the most informative stripped stream.
* :func:`append_detail` joins an *already-derived* detail onto a message; use it
  when the caller has computed the detail itself (for example to branch on its
  content) and must not derive it twice.
* :func:`with_detail` is the convenience wrapper that derives and appends in one
  call.

All three are pure and read no ambient state; :func:`command_detail` and
:func:`append_detail` take the secrets to hide as an explicit ``secrets``
argument. A caller that holds the run's secrets
passes them; otherwise the message is hidden where it leaves lading (the log
hooks, the exception sanitizing and the command line's printer of
:mod:`lading.utils.secret_scope`).

Dependent modules that render command failures —
:mod:`lading.commands.lockfile`, :mod:`lading.commands.bump_lockfiles`,
:mod:`lading.commands.publish_preflight`,
:mod:`lading.commands.publish_index_check`, and
:mod:`lading.workspace.metadata` — must call these helpers rather than
re-implementing the idiom inline.
"""

import collections.abc as cabc
import logging
import os
import shlex
import typing as typ

from lading.utils.redaction import redact_text

if typ.TYPE_CHECKING:
    from logging import Logger as LoggerType
    from pathlib import Path as PathType

_LOGGER = logging.getLogger(__name__)


def format_command(command: cabc.Sequence[str]) -> str:
    """Return a shell-style representation of ``command`` for logging.

    Parameters
    ----------
    command : Sequence[str]
        Command and arguments to render.

    Returns
    -------
    str
        The shell-quoted command, or an empty string when ``command`` is
        empty.

    Examples
    --------
    >>> format_command(["cargo", "build", "--offline"])
    'cargo build --offline'
    """
    if not command:
        _LOGGER.warning(
            "format_command received an empty command sequence; this is likely a bug."
        )
        return ""
    return shlex.join(command)


def log_command_invocation(
    logger: LoggerType,
    command: cabc.Sequence[str],
    cwd: PathType | None,
) -> None:
    """Log ``command`` with optional ``cwd`` using ``logger``."""
    rendered = format_command(command) or "<empty command>"
    if cwd is None:
        logger.info("Running external command: %s", rendered)
    else:
        logger.info("Running external command: %s (cwd=%s)", rendered, cwd)


def selected_command_output(stdout: str, stderr: str) -> str:
    """Select the raw command output before redaction or classification.

    Returns
    -------
    str
        Non-blank standard error, falling back to standard output.
    """
    return stderr if stderr.strip() else stdout


def command_detail(
    stdout: str, stderr: str, *, secrets: cabc.Sequence[str] = ()
) -> str:
    """Return the most informative stripped output stream for a failure.

    ``stderr`` is preferred; ``stdout`` is the fallback when stderr strips to
    nothing. This is the canonical home for the idiom (issue #102) — call
    sites must not re-implement it.

    Parameters
    ----------
    stdout : str
        Captured standard-output stream of the failed command.
    stderr : str
        Captured standard-error stream of the failed command.
    secrets : cabc.Sequence[str]
        Exact values to replace in the detail; nothing else is hidden.

    Returns
    -------
    str
        Stripped ``stderr`` when non-empty, otherwise stripped ``stdout``,
        otherwise the empty string. Secrets are replaced before stripping.

    Examples
    --------
    >>> command_detail("out", "err")
    'err'
    >>> command_detail("out", "  ")
    'out'
    >>> command_detail("", "")
    ''
    >>> command_detail("", "token abc", secrets=("abc",))
    'token <redacted>'
    """
    return redact_text(selected_command_output(stdout, stderr), secrets).strip()


def append_detail(
    message: str,
    detail: str,
    *,
    separator: str = ": ",
    secrets: cabc.Sequence[str] = (),
) -> str:
    """Append an already-derived ``detail`` to ``message`` when non-empty.

    Use this when the caller has already computed ``detail`` (typically via
    :func:`command_detail`, for example to branch on its content) and wants to
    avoid deriving it twice. :func:`with_detail` is the convenience wrapper that
    derives the detail and appends it in a single call.

    Parameters
    ----------
    message : str
        Base failure message to which the detail is appended.
    detail : str
        Pre-derived detail string; appended verbatim only when non-empty.
    separator : str, optional
        String joining ``message`` and ``detail``. Defaults to ``": "``.
    secrets : cabc.Sequence[str]
        Exact values to replace in the joined text; nothing else is hidden.

    Returns
    -------
    str
        ``message`` unchanged when ``detail`` is empty, otherwise
        ``message`` joined to ``detail`` by ``separator``, with ``secrets``
        replaced.

    Examples
    --------
    >>> append_detail("Build failed", "boom")
    'Build failed: boom'
    >>> append_detail("Build failed", "")
    'Build failed'
    """
    if not detail:
        return message
    return redact_text(f"{message}{separator}{detail}", secrets)


def with_detail(
    message: str,
    stdout: str,
    stderr: str,
    *,
    separator: str = ": ",
) -> str:
    """Append command output detail to ``message`` when any is present.

    Derives the detail with :func:`command_detail` and appends it with
    :func:`append_detail`.

    Parameters
    ----------
    message : str
        Base failure message to which the detail is appended.
    stdout : str
        Captured standard-output stream of the failed command.
    stderr : str
        Captured standard-error stream of the failed command.
    separator : str, optional
        String joining ``message`` and the derived detail. Defaults to
        ``": "``.

    Returns
    -------
    str
        ``message`` unchanged when neither stream yields detail, otherwise
        ``message`` joined to the derived detail by ``separator``.

    Examples
    --------
    >>> with_detail("Build failed", "", "boom")
    'Build failed: boom'
    >>> with_detail("Build failed", "", "")
    'Build failed'
    """
    return append_detail(message, command_detail(stdout, stderr), separator=separator)


def c_locale_env(
    base_env: cabc.Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return ``base_env`` with the C locale forced for message stability.

    Parameters
    ----------
    base_env : Mapping[str, str] or None, optional
        Environment to extend. ``None`` starts from the current process
        environment, matching what an unset ``env`` would give the subprocess.

    Returns
    -------
    dict[str, str]
        A copy of the environment with ``LC_ALL``, ``LANG``, and ``LANGUAGE``
        pinned so tools emit their untranslated diagnostics.

    Notes
    -----
    ``git`` and ``cargo`` translate their diagnostics through gettext, so any
    caller that classifies a failure by matching the English text must pin the
    locale first; otherwise a localized machine silently misclassifies the
    failure. ``LANGUAGE`` is cleared rather than set because it overrides
    ``LC_ALL`` for message translation when non-empty.

    Examples
    --------
    >>> c_locale_env({"CARGO_TERM_COLOR": "never"})
    {'CARGO_TERM_COLOR': 'never', 'LC_ALL': 'C', 'LANG': 'C', 'LANGUAGE': ''}
    """
    merged = dict(os.environ if base_env is None else base_env)
    merged.update({"LC_ALL": "C", "LANG": "C", "LANGUAGE": ""})
    return merged


__all__ = [
    "append_detail",
    "c_locale_env",
    "command_detail",
    "format_command",
    "log_command_invocation",
    "selected_command_output",
    "with_detail",
]
