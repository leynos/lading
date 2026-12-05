"""cmd-mox-backed implementation of the command runner port.

This module adapts cmd-mox's IPC server to the ``CommandRunner`` protocol
defined in :mod:`lading.runtime`, so tests can route ``cargo`` and ``git``
invocations through recorded cmd-mox expectations instead of spawning real
subprocesses. :func:`cmd_mox_runner` is the adapter entry point: it validates
the cmd-mox environment (the IPC socket path and the ``CMOX_IPC_TIMEOUT``
timeout), normalizes cargo subcommands to the namespaced names cmd-mox
expects, sends the invocation over the IPC socket, and runs passthrough
directives locally through :mod:`lading.runtime.subprocess_runner` so streaming
output is preserved.

It is the test-time counterpart of the production
:mod:`lading.runtime.subprocess_runner` adapter. Command modules such as
:mod:`lading.commands.publish_execution` and :mod:`lading.workspace.metadata`
type against the shared ``CommandRunner`` protocol and accept either adapter,
so swapping this runner in (typically via
:func:`lading.workspace.metadata.use_command_runner`) requires no change at the
call sites. The two operator-facing IPC-timeout error messages have their
single canonical home here as the module constants
:data:`INVALID_IPC_TIMEOUT_MESSAGE` and
:data:`NON_POSITIVE_IPC_TIMEOUT_MESSAGE`; no other module should duplicate
them.
"""

import collections.abc as cabc
import logging
import math
import os
import sys
import typing as typ
from pathlib import Path

from cmd_mox import command_runner, ipc
from cmd_mox import environment as env_mod

from lading.runtime import (
    CaptureControls,
    LadingError,
    SubprocessContext,
    coerce_text,
)
from lading.runtime.subprocess_runner import (
    invoke_via_subprocess,
    split_command,
    write_to_sink,
)
from lading.utils.process import log_command_invocation

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from lading.runtime.relay_events import StreamName
    from lading.runtime.stream_relay import TextSink

_LOGGER = logging.getLogger(__name__)

_CMD_MOX_TIMEOUT_DEFAULT = 5.0

# Canonical operator-facing IPC-timeout messages (issue #98): these exist
# only here; no other module may duplicate them.
INVALID_IPC_TIMEOUT_MESSAGE = "Invalid CMOX_IPC_TIMEOUT value"
NON_POSITIVE_IPC_TIMEOUT_MESSAGE = "CMOX_IPC_TIMEOUT must be positive"


class CmdMoxError(LadingError):
    """Raised when the cmd-mox command runner cannot complete an invocation."""


class _PassthroughDirective(typ.Protocol):
    """Subset of cmd-mox passthrough directive fields consumed here."""

    invocation_id: str
    lookup_path: str
    extra_env: cabc.Mapping[str, str] | None


def cmd_mox_runner(
    command: cabc.Sequence[str],
    *,
    cwd: Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    controls: CaptureControls | None = None,
) -> tuple[int, str, str]:
    """Route ``command`` through cmd-mox's IPC server.

    Parameters
    ----------
    command : cabc.Sequence[str]
        Command vector to invoke through cmd-mox.
    cwd : Path | None
        Working directory to expose to the invocation via ``PWD``.
    env : cabc.Mapping[str, str] | None
        Environment overrides to merge into the invocation environment.
    controls : CaptureControls | None
        Optional stream and deadline controls. ``echo_stderr`` is honoured for
        both stubbed and passthrough responses. ``timeout`` applies only to a
        locally executed passthrough subprocess; the cmd-mox IPC call itself is
        bounded by ``CMOX_IPC_TIMEOUT`` instead.

    Returns
    -------
    tuple[int, str, str]
        Exit code, stdout text, and stderr text returned by cmd-mox or a
        passthrough subprocess.

    Raises
    ------
    CmdMoxError
        If the cmd-mox IPC socket is not configured, or if the IPC timeout is
        unparseable, non-finite, or non-positive.
    ValueError
        If ``command`` is empty, or if the cmd-mox response does not include an
        exit code.
    CommandSpawnError
        If a passthrough command cannot be spawned.
    CommandTimeoutError
        If ``controls.timeout`` expires while a passthrough command runs.

    Notes
    -----
    Timeout validation, command splitting, command normalization, environment
    construction, IPC invocation, passthrough handling, and response processing
    are delegated to the focused helpers in this module.

    Examples
    --------
    >>> exit_code, stdout, stderr = cmd_mox_runner(  # doctest: +SKIP
    ...     ["cargo", "metadata"], controls=CaptureControls(echo_stdout=False)
    ... )
    """
    timeout = _prepare_cmd_mox_context()
    invocation = _build_invocation(command, cwd, env)
    return _dispatch_invocation(
        invocation,
        timeout=timeout,
        controls=controls or CaptureControls(),
    )


def _build_invocation(
    command: cabc.Sequence[str],
    cwd: Path | None,
    env: cabc.Mapping[str, str] | None,
) -> ipc.Invocation:
    """Return the cmd-mox invocation for ``command`` in its environment."""
    program, args = split_command(command)
    invocation_program, invocation_args = normalize_cmd_mox_command(program, args)
    return ipc.Invocation(
        command=invocation_program,
        args=invocation_args,
        stdin="",
        env=_build_cmd_mox_invocation_env(cwd, env),
    )


def _dispatch_invocation(
    invocation: ipc.Invocation,
    *,
    timeout: float,
    controls: CaptureControls,
) -> tuple[int, str, str]:
    """Send ``invocation`` to cmd-mox and decode its response."""
    response = ipc.invoke_server(invocation, timeout)
    response, streamed = _handle_cmd_mox_passthrough(
        response,
        invocation,
        timeout=timeout,
        controls=controls,
    )
    return _process_cmd_mox_response(response, streamed=streamed, controls=controls)


def _prepare_cmd_mox_context() -> float:
    """Return cmd-mox IPC timeout after validating environment state."""
    if not os.environ.get(env_mod.CMOX_IPC_SOCKET_ENV):
        message = "cmd-mox stub requested but CMOX_IPC_SOCKET is unset"
        raise CmdMoxError(message)
    return _resolve_cmd_mox_timeout(os.environ.get(env_mod.CMOX_IPC_TIMEOUT_ENV))


def _resolve_cmd_mox_timeout(raw_timeout: str | None) -> float:
    """Return the validated IPC timeout, defaulting when ``raw_timeout`` is None."""
    if raw_timeout is None:
        return _CMD_MOX_TIMEOUT_DEFAULT
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError) as exc:
        _LOGGER.warning(
            "Rejecting CMOX_IPC_TIMEOUT=%r: value is not a number", raw_timeout
        )
        raise CmdMoxError(INVALID_IPC_TIMEOUT_MESSAGE) from exc
    # Reject every value that is not a finite positive number. NaN compares
    # false against everything, and an infinite timeout slips past ``> 0`` yet
    # the socket layer rejects it with OverflowError when applied, so require
    # finiteness explicitly alongside the positivity guard.
    if not math.isfinite(timeout) or timeout <= 0:
        _LOGGER.warning(
            "Rejecting CMOX_IPC_TIMEOUT=%r: %s is not a finite positive number",
            raw_timeout,
            timeout,
        )
        raise CmdMoxError(NON_POSITIVE_IPC_TIMEOUT_MESSAGE)
    return timeout


def _build_cmd_mox_invocation_env(
    cwd: Path | None, env: cabc.Mapping[str, str] | None
) -> dict[str, str]:
    """Return the process environment merged with ``env`` and a ``PWD`` override."""
    invocation_env = dict(os.environ)
    if env is not None:
        invocation_env.update({key: str(value) for key, value in env.items()})
    if cwd is not None:
        invocation_env["PWD"] = str(cwd)
    return invocation_env


def _process_cmd_mox_response(
    response: object,
    *,
    streamed: bool,
    controls: CaptureControls,
) -> tuple[int, str, str]:
    """Apply environment updates and return the decoded response payloads."""
    _apply_cmd_mox_environment(getattr(response, "env", {}))
    full_stdout = coerce_text(getattr(response, "stdout", ""))
    full_stderr = coerce_text(getattr(response, "stderr", ""))
    if not streamed:
        if controls.echo_stdout:
            _echo_buffered_output(full_stdout, sys.stdout, "stdout")
        if controls.echo_stderr:
            _echo_buffered_output(full_stderr, sys.stderr, "stderr")
    stdout_text = _capped(full_stdout, controls.max_capture_chars)
    stderr_text = _capped(full_stderr, controls.max_capture_chars)
    exit_code = getattr(response, "exit_code", None)
    if exit_code is None:
        message = "cmd-mox response did not include an exit code"
        raise ValueError(message)
    return exit_code, stdout_text, stderr_text


def normalize_cmd_mox_command(
    program: str,
    args: tuple[str, ...],
) -> tuple[str, list[str]]:
    """Return the command name and argument list for cmd-mox invocations.

    Parameters
    ----------
    program:
        Executable name from the original command vector.
    args:
        Positional arguments from the original command vector.

    Returns
    -------
    tuple[str, list[str]]
        The ``invocation_program`` and ``invocation_args`` to send to cmd-mox.

    Notes
    -----
    When :func:`_should_namespace_cargo_command` is true, cargo subcommands are
    namespaced for cmd-mox expectations by changing ``program`` and ``args`` to
    ``f"{program}::{args[0]}"`` and ``list(args[1:])``. Cargo metadata remains
    unnamespaced because existing fixtures match it as ``cargo metadata``.
    """
    invocation_program = program
    invocation_args = list(args)
    if _should_namespace_cargo_command(program, args):
        invocation_program = f"{program}::{args[0]}"
        invocation_args = list(args[1:])
    return invocation_program, invocation_args


def _should_namespace_cargo_command(program: str, args: tuple[str, ...]) -> bool:
    """Return True for cargo subcommands other than ``metadata``."""
    if program != "cargo" or not args:
        return False
    return args[0] != "metadata"


def _handle_cmd_mox_passthrough(
    response: object,
    invocation: ipc.Invocation,
    *,
    timeout: float,
    controls: CaptureControls,
) -> tuple[object, bool]:
    """Run passthrough commands locally to preserve streaming semantics."""
    directive = getattr(response, "passthrough", None)
    if directive is None:
        return response, False

    passthrough_env = _build_cmd_mox_passthrough_env(directive, invocation)
    resolved = command_runner.resolve_command_with_override(
        invocation.command,
        passthrough_env.get("PATH", ""),
        os.environ.get(f"{env_mod.CMOX_REAL_COMMAND_ENV_PREFIX}{invocation.command}"),
    )
    if isinstance(resolved, ipc.Response):
        passthrough_result = ipc.PassthroughResult(
            invocation_id=directive.invocation_id,
            stdout=resolved.stdout,
            stderr=resolved.stderr,
            exit_code=resolved.exit_code,
        )
        return ipc.report_passthrough_result(passthrough_result, timeout), False

    cwd_value = passthrough_env.get("PWD")
    cwd = None if not cwd_value else Path(cwd_value)
    context = SubprocessContext(
        cwd=cwd,
        env=passthrough_env,
        stdin_data=invocation.stdin or None,
        echo_stdout=controls.echo_stdout,
        echo_stderr=controls.echo_stderr,
        timeout=controls.timeout,
        max_capture_chars=controls.max_capture_chars,
    )
    passthrough_command = (str(resolved), *invocation.args)
    # This passthrough path calls ``invoke_via_subprocess`` directly rather than
    # going through ``subprocess_runner``, so the single INFO invocation record
    # must be emitted here; otherwise these external commands log nothing.
    log_command_invocation(_LOGGER, passthrough_command, cwd)
    exit_code, stdout, stderr = invoke_via_subprocess(
        str(resolved),
        tuple(invocation.args),
        context,
    )
    passthrough_result = ipc.PassthroughResult(
        invocation_id=directive.invocation_id,
        stdout=stdout,
        stderr=stderr,
        exit_code=exit_code,
    )
    final_response = ipc.report_passthrough_result(passthrough_result, timeout)
    return final_response, True


def _build_cmd_mox_passthrough_env(
    directive: _PassthroughDirective,
    invocation: ipc.Invocation,
) -> dict[str, str]:
    """Return the merged environment with a filtered ``PATH`` for passthrough."""
    env = command_runner.prepare_environment(
        directive.lookup_path,
        dict(directive.extra_env or {}),
        dict(invocation.env),
    )
    env["PATH"] = _merge_cmd_mox_path_entries(
        env.get("PATH"),
        directive.lookup_path,
    )
    return env


def _merge_cmd_mox_path_entries(
    current_path: str | None,
    lookup_path: str,
) -> str:
    """Combine PATH entries, dropping duplicates and the cmd-mox shim directory."""
    shim_dir = _cmd_mox_shim_directory()
    merged: list[str] = []
    seen: set[str] = set()

    def _add_entries(raw: str | None) -> None:
        """Append unseen non-shim PATH entries to the merged path."""
        if not raw:
            return
        for entry in raw.split(os.pathsep):
            candidate = entry.strip()
            if not candidate:
                continue
            if shim_dir is not None and Path(candidate) == shim_dir:
                continue
            if candidate in seen:
                continue
            merged.append(candidate)
            seen.add(candidate)

    _add_entries(current_path)
    _add_entries(lookup_path)
    return os.pathsep.join(merged)


def _cmd_mox_shim_directory() -> Path | None:
    """Return the cmd-mox shim directory, or None when the IPC socket is unset."""
    socket_path = os.environ.get(env_mod.CMOX_IPC_SOCKET_ENV)
    if not socket_path:
        return None
    return Path(socket_path).parent


def _apply_cmd_mox_environment(env: cabc.Mapping[str, str] | None) -> None:
    """Merge cmd-mox supplied environment updates into ``os.environ``."""
    if not env:
        return
    os.environ.update({str(key): str(value) for key, value in env.items()})


def _capped(text: str, max_capture_chars: int | None) -> str:
    """Return ``text`` truncated to the capture cap, when one is set."""
    if max_capture_chars is None or len(text) <= max_capture_chars:
        return text
    return text[:max_capture_chars]


def _echo_buffered_output(
    payload: str,
    sink: TextSink,
    stream: StreamName,
) -> None:
    """Emit buffered cmd-mox output so callers still see command logs."""
    if not payload:
        return
    write_to_sink(sink, payload, stream)
