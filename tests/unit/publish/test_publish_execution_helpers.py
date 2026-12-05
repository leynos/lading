"""Focused tests for publish execution helpers."""

import importlib
import io
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from cmd_mox import ipc as cmd_mox_ipc

from lading.commands import publish_execution
from lading.commands.publish import PublishPreflightError
from lading.runtime import CaptureControls
from lading.runtime.stream_relay import RelayCapture, relay_decoded
from lading.testing import cmd_mox_runner

subprocess_runner = importlib.import_module("lading.runtime.subprocess_runner")
process_env = importlib.import_module("lading.runtime.process_env")


class _MockCmdMoxEnv:
    """Minimal cmd-mox environment module stub."""

    CMOX_IPC_SOCKET_ENV = "CMOX_IPC_SOCKET"
    CMOX_IPC_TIMEOUT_ENV = "CMOX_IPC_TIMEOUT"
    CMOX_REAL_COMMAND_ENV_PREFIX = "CMOX_REAL_"


class _MockCmdMoxIPC:
    """Minimal cmd-mox IPC module stub for passthrough handling."""

    class Response:
        """Sentinel response type used by passthrough resolution checks."""

    class PassthroughResult:
        """Payload sent back to cmd-mox after passthrough execution."""

        def __init__(
            self,
            invocation_id: str,
            stdout: str,
            stderr: str,
            exit_code: int,
        ) -> None:
            """Store the invocation ID, output streams, and exit code for cmd-mox."""
            self.invocation_id = invocation_id
            self.stdout = stdout
            self.stderr = stderr
            self.exit_code = exit_code

    def report_passthrough_result(self, result: object, timeout: float) -> object:
        """Return ``result`` to emulate reporting a passthrough result."""
        del timeout
        return result


class _MockCommandRunner:
    """Minimal cmd-mox command runner stub for passthrough resolution."""

    def prepare_environment(
        self,
        lookup_path: str,
        extra_env: dict[str, str],
        invocation_env: dict[str, str],
    ) -> dict[str, str]:
        """Merge lookup path, extra env, and invocation env."""
        return {"PATH": lookup_path} | extra_env | invocation_env

    def resolve_command_with_override(
        self, command: str, path: str, override: str | None
    ) -> Path:
        """Resolve the underlying command to the current Python executable."""
        del command, path, override
        return Path(sys.executable)


class _Env:
    """Environment constant holder mimicking the cmd-mox env module."""

    CMOX_IPC_SOCKET_ENV = "CMOX_IPC_SOCKET"
    CMOX_REAL_COMMAND_ENV_PREFIX = "CMOX_REAL_"


class _IPC:
    """IPC module double exposing the cmd-mox Response and PassthroughResult."""

    class Response:
        """Response double holding captured stdout, stderr, and exit code."""

        def __init__(
            self, stdout: str = "", stderr: str = "", exit_code: int = 0
        ) -> None:
            """Store the canned stdout, stderr, and exit code."""
            self.stdout = stdout
            self.stderr = stderr
            self.exit_code = exit_code

    class PassthroughResult:
        """Minimal passthrough-result stand-in for the IPC double."""

        def __init__(
            self, invocation_id: str, stdout: str, stderr: str, exit_code: int
        ) -> None:
            """Store the invocation ID, output streams, and exit code."""
            self.invocation_id = invocation_id
            self.stdout = stdout
            self.stderr = stderr
            self.exit_code = exit_code

    def report_passthrough_result(self, result: object, timeout: float) -> Response:
        """Wrap the passthrough result's output and exit code in a Response."""
        return self.Response(
            stdout=getattr(result, "stdout", ""),
            stderr=getattr(result, "stderr", ""),
            exit_code=getattr(result, "exit_code", 0),
        )


@pytest.fixture
def mock_cmd_mox_modules(tmp_path: Path) -> SimpleNamespace:
    """Provide complete cmd-mox module stubs for passthrough handling.

    Parameters
    ----------
    tmp_path : Path
        Pytest temporary directory used to build the stubbed shim paths.

    Returns
    -------
    SimpleNamespace
        Namespace exposing the env module, IPC module, and command runner
        stubs.

    Examples
    --------
    >>> def test_uses_stubs(mock_cmd_mox_modules):  # doctest: +SKIP
    ...     mock_cmd_mox_modules.env_module.CMOX_IPC_SOCKET_ENV
    ...     mock_cmd_mox_modules.ipc_module.Response
    ...     mock_cmd_mox_modules.command_runner
    """

    class _CommandRunner:
        """Command runner double that adds a shim directory and canned output."""

        def prepare_environment(
            self,
            lookup_path: str,
            extra_env: dict[str, str],
            invocation_env: dict[str, str],
        ) -> dict[str, str]:
            """Build a PATH with the shim and /usr/bin; extra env may override it."""
            shim_dir = tmp_path / "cmox" / "shim"
            return (
                {"PATH": f"{lookup_path}{os.pathsep}{shim_dir}{os.pathsep}/usr/bin"}
                | extra_env
                | invocation_env
            )

        def resolve_command_with_override(
            self, command: str, path: str, override: str | None
        ) -> _IPC.Response:
            """Return a canned passthrough Response, skipping real resolution."""
            return _IPC.Response(stdout="pass", stderr="through", exit_code=0)

    return SimpleNamespace(
        env_module=_Env,
        ipc_module=_IPC,
        command_runner=_CommandRunner,
    )


def test_build_cmd_mox_invocation_env_merges_overrides(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Explicit env values should override the base invocation environment."""
    monkeypatch.setenv("EXISTING", "keep")
    workspace_root = tmp_path / "workspace"
    value_path = workspace_root / "value"
    env = cmd_mox_runner._build_cmd_mox_invocation_env(
        workspace_root,
        {"NEW": str(value_path)},
    )

    assert env["PWD"] == str(workspace_root), (
        "the workspace root must supply the invocation's working directory"
    )
    assert env["NEW"] == str(value_path), (
        "an explicit override must be merged and stringified into the environment"
    )
    assert env["EXISTING"] == "keep", (
        "pre-existing environment entries must survive the merge"
    )


def test_build_cmd_mox_invocation_env_prefers_cwd_over_pwd_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Explicit cwd should win even when env overrides include PWD."""
    workspace_root = tmp_path / "workspace"
    env = cmd_mox_runner._build_cmd_mox_invocation_env(
        workspace_root,
        {"PWD": "/root/repo", "OTHER": "ok"},
    )

    assert env["PWD"] == str(workspace_root), (
        "the explicit cwd must win over a PWD supplied in the overrides"
    )
    assert env["OTHER"] == "ok", (
        "unrelated overrides must still be merged alongside the PWD rewrite"
    )


def test_process_cmd_mox_response_updates_environment(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Buffered cmd-mox responses should update os.environ and be echoed."""
    monkeypatch.delenv("ADDED_VAR", raising=False)

    class _Response:
        """Buffered response double with env, output streams, and exit status."""

        def __init__(self) -> None:
            """Set a canned env update, output streams, and exit code 3."""
            self.env = {"ADDED_VAR": "yes"}
            self.stdout = "out\n"
            self.stderr = "err\n"
            self.exit_code = 3

    exit_code, stdout, stderr = cmd_mox_runner._process_cmd_mox_response(
        _Response(),
        streamed=False,
        controls=CaptureControls(),
    )
    captured = capsys.readouterr()

    assert os.environ["ADDED_VAR"] == "yes", (
        "environment updates from the response must be applied to os.environ"
    )
    assert captured.out.endswith("out\n"), "buffered stdout must be echoed to stdout"
    assert captured.err.endswith("err\n"), "buffered stderr must be echoed to stderr"
    assert exit_code == 3, "the response's exit code must be returned unchanged"
    assert stdout == "out\n", "the response's stdout must be returned verbatim"
    assert stderr == "err\n", "the response's stderr must be returned verbatim"


def test_process_cmd_mox_response_rejects_missing_exit_code() -> None:
    """Malformed cmd-mox responses should not be treated as success."""
    response = SimpleNamespace(stdout="out", stderr="err")

    with pytest.raises(ValueError, match="exit code"):
        cmd_mox_runner._process_cmd_mox_response(
            response, streamed=False, controls=CaptureControls()
        )


def test_handle_cmd_mox_passthrough_returns_unmodified_response() -> None:
    """When no passthrough directive is present, the response should be returned."""
    response = SimpleNamespace()
    invocation = cmd_mox_ipc.Invocation(command="", args=[], stdin="", env={})

    returned, streamed = cmd_mox_runner._handle_cmd_mox_passthrough(
        response, invocation, timeout=1.0, controls=CaptureControls()
    )

    assert returned is response, (
        "without a passthrough directive the very same response must come back"
    )
    assert streamed is False, "a response with no passthrough is never streamed"


def test_handle_cmd_mox_passthrough_reports_response(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mock_cmd_mox_modules: SimpleNamespace,
) -> None:
    """Passthrough directives resolved to responses should be reported back."""
    socket_path = str(tmp_path / "cmox" / "shim" / "socket")
    monkeypatch.setenv("CMOX_IPC_SOCKET", socket_path)
    monkeypatch.setattr(cmd_mox_runner, "env_mod", mock_cmd_mox_modules.env_module)
    monkeypatch.setattr(cmd_mox_runner, "ipc", mock_cmd_mox_modules.ipc_module())
    monkeypatch.setattr(
        cmd_mox_runner, "command_runner", mock_cmd_mox_modules.command_runner()
    )

    directive = SimpleNamespace(
        invocation_id="123",
        lookup_path=str(tmp_path / "cmox" / "bin"),
        extra_env={"EXTRA": "1"},
    )
    invocation = cmd_mox_ipc.Invocation(
        command="cargo",
        args=["test"],
        stdin="",
        env={"PATH": str(tmp_path / "cmox" / "bin")},
    )
    response = SimpleNamespace(passthrough=directive)

    returned, streamed = cmd_mox_runner._handle_cmd_mox_passthrough(
        response,
        invocation,
        timeout=1.0,
        controls=CaptureControls(),
    )

    assert streamed is False, (
        "a locally resolved canned response leaves streaming untouched"
    )
    assert isinstance(returned, mock_cmd_mox_modules.ipc_module.Response), (
        "the reported passthrough result must come back as an IPC response"
    )
    assert returned.stdout == "pass", (
        "the resolved command's stdout must be carried into the reported result"
    )


def test_handle_cmd_mox_passthrough_uses_pwd_for_cwd(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Passthrough subprocesses should run with cwd derived from PWD."""
    shim_socket = tmp_path / "cmox" / "shim" / "socket"
    shim_socket.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CMOX_IPC_SOCKET", str(shim_socket))
    monkeypatch.setattr(cmd_mox_runner, "env_mod", _MockCmdMoxEnv())
    monkeypatch.setattr(cmd_mox_runner, "ipc", _MockCmdMoxIPC())
    monkeypatch.setattr(cmd_mox_runner, "command_runner", _MockCommandRunner())

    directive = SimpleNamespace(
        invocation_id="cwd-test",
        lookup_path=str(tmp_path / "cmox" / "bin"),
        extra_env={},
    )
    expected_cwd = tmp_path / "workspace"
    invocation = cmd_mox_ipc.Invocation(
        command="git",
        args=["status"],
        stdin="",
        env={
            "PATH": str(tmp_path / "cmox" / "bin"),
            "PWD": str(expected_cwd),
        },
    )
    captured: dict[str, Path | None] = {"cwd": None}

    def _fake_invoke_via_subprocess(
        program: str,
        args: tuple[str, ...],
        context: subprocess_runner.SubprocessContext,
    ) -> tuple[int, str, str]:
        """Record the requested cwd and report success without spawning."""
        del program, args
        captured["cwd"] = context.cwd
        return 0, "", ""

    monkeypatch.setattr(
        cmd_mox_runner, "invoke_via_subprocess", _fake_invoke_via_subprocess
    )
    response = SimpleNamespace(passthrough=directive)

    returned, streamed = cmd_mox_runner._handle_cmd_mox_passthrough(
        response,
        invocation,
        timeout=1.0,
        controls=CaptureControls(),
    )

    assert streamed is True, "a subprocess passthrough must be reported as streamed"
    assert isinstance(returned, _MockCmdMoxIPC.PassthroughResult), (
        "the passthrough outcome must be reported back to cmd-mox"
    )
    assert captured["cwd"] == expected_cwd, (
        "the passthrough subprocess must run in the working directory from PWD"
    )


@pytest.mark.usefixtures("use_real_invoke")
def test_invoke_via_subprocess_surfaces_spawn_errors() -> None:
    """Failed spawns should raise PublishPreflightError with context."""
    with pytest.raises(PublishPreflightError):
        publish_execution.invoke(("definitely-not-a-command",))


def test_invoke_via_subprocess_writes_stdin() -> None:
    """Successful invocations should write provided stdin data."""
    context = subprocess_runner.SubprocessContext(
        cwd=None, env=None, stdin_data="payload"
    )
    script = "import sys; data=sys.stdin.read(); sys.stdout.write(data)"

    exit_code, stdout, stderr = subprocess_runner.invoke_via_subprocess(
        sys.executable,
        ("-c", script),
        context,
    )

    assert exit_code == 0, "a completed invocation must report a zero exit code"
    assert stdout == "payload", (
        "the payload written to stdin must be relayed back to stdout"
    )
    assert not stderr, "a clean invocation must produce no stderr output"


def test_normalize_environment_stringifies_values() -> None:
    """Environment dictionaries should be coerced to string values."""
    result = subprocess_runner.normalize_environment({"PATH": Path.cwd()})

    assert result == {"PATH": str(Path.cwd())}, (
        "non-string environment values must be coerced with str()"
    )


def test_merge_cmd_mox_path_entries_filters_shim(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Shim directories should be removed and duplicate entries deduplicated."""
    shim_dir = tmp_path / "cmox" / "shim"
    monkeypatch.setenv("CMOX_IPC_SOCKET", f"{shim_dir}/socket")

    merged = cmd_mox_runner._merge_cmd_mox_path_entries(
        f"{shim_dir}{os.pathsep}/usr/bin{os.pathsep}",
        f"/opt/tools{os.pathsep}/usr/bin",
    )

    assert shim_dir.as_posix() not in merged, (
        "the cmd-mox shim directory must be dropped from the merged PATH"
    )
    assert "/usr/bin" in merged, (
        "a shared entry must survive deduplication into the merged PATH"
    )
    assert "/opt/tools" in merged, (
        "entries from the lookup path must be appended to the merged PATH"
    )


def test_relay_decoded_decodes_and_buffers_text() -> None:
    """Stream relaying should buffer decoded text and write to sinks."""
    source = io.BytesIO("hello\nworld\u20ac".encode()[:-1])
    sink = io.StringIO()
    buffer: list[str] = []

    relay_decoded(source, sink, RelayCapture(buffer, "stdout"))

    assert "".join(buffer).startswith("hello\nworld"), (
        "decoded text must be accumulated into the capture buffer"
    )
    assert sink.getvalue().startswith("hello\nworld"), (
        "decoded text must also be mirrored to the sink"
    )


def test_write_to_sink_handles_broken_pipe() -> None:
    """Broken pipes should be swallowed and return None."""

    class _Broken:
        """Sink double whose writes and flushes always raise BrokenPipeError."""

        def write(self, _: str, /) -> int:
            """Raise BrokenPipeError to simulate a closed pipe on write."""
            raise BrokenPipeError

        def flush(self, /) -> None:
            """Raise BrokenPipeError to simulate a closed pipe on flush."""
            raise BrokenPipeError

    assert subprocess_runner.write_to_sink(None, "payload", "stdout") is None, (
        "writing to a missing sink must be a no-op"
    )
    assert subprocess_runner.write_to_sink(_Broken(), "payload", "stdout") is None, (
        "a broken pipe must be swallowed rather than raised"
    )


def test_apply_cmd_mox_environment_and_echo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Environment updates and buffered echoing should be no-ops for empty input."""
    monkeypatch.delenv("NEW_CMD_ENV", raising=False)

    cmd_mox_runner._apply_cmd_mox_environment({"NEW_CMD_ENV": "present"})
    cmd_mox_runner._echo_buffered_output("", io.StringIO(), "stdout")

    assert os.environ["NEW_CMD_ENV"] == "present", (
        "environment overrides must be applied to the process environment"
    )


def test_cmd_mox_shim_directory_without_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    """Shim directory helper should return None when socket is unset."""
    monkeypatch.delenv("CMOX_IPC_SOCKET", raising=False)

    assert cmd_mox_runner._cmd_mox_shim_directory() is None, (
        "an unset CMOX_IPC_SOCKET means there is no shim directory"
    )


def test_log_subprocess_environment_logs_names_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Environment logging names overridden variables but never their values."""
    caplog.set_level("DEBUG", logger="lading.runtime.process_env")

    process_env.log_subprocess_environment({
        "TOKEN": "secret",
        "LADING_TEST_PROBE": "value",
    })

    assert "LADING_TEST_PROBE" in caplog.text, (
        "an overridden variable's name must be logged"
    )
    assert "secret" not in caplog.text, "a value must never be logged"
    assert "value" not in caplog.text, "a value must never be logged"
