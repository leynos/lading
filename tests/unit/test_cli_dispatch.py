"""Unit tests for ``lading.cli`` subcommand dispatch.

Covers ``cli.main`` selecting a command, rejecting a missing or invalid
subcommand, and translating a rejected ``--log-level`` into an exit code.
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

import pytest

from lading import cli, cli_entrypoint
from lading import config as config_module
from lading.commands import bump as bump_command
from lading.commands import publish as publish_command
from tests.helpers.cli_diagnostics import normalize_diagnostic
from tests.helpers.cli_workspace import make_workspace, preserve_root_logger
from tests.helpers.cwd import chdir_for_test
from tests.unit.test_cli_facade import CommandDispatchCase


@pytest.mark.usefixtures("minimal_config")
@pytest.mark.parametrize(
    "case",
    [
        CommandDispatchCase(
            command_module=bump_command,
            command_name="bump",
            return_value="bump summary",
            cli_args=["--workspace-root", "{tmp_path}", "bump", "7.8.9"],
            expected_version="7.8.9",
        ),
        CommandDispatchCase(
            command_module=publish_command,
            command_name="publish",
            return_value="publish placeholder",
            cli_args=["publish", "--workspace-root", "{tmp_path}"],
        ),
    ],
)
def test_main_dispatches_command(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: CommandDispatchCase,
) -> None:
    """Route subcommands through their placeholder implementations."""
    called: dict[str, typ.Any] = {}

    workspace_graph = make_workspace(tmp_path.resolve())

    def fake_run(*args: object, **kwargs: object) -> str:
        """Record the call arguments and return the case's canned value."""
        called["args"] = args
        called["kwargs"] = kwargs
        return case.return_value

    monkeypatch.setattr(case.command_module, "run", fake_run)
    monkeypatch.setattr(cli, "load_workspace", lambda _: workspace_graph)
    args = [arg.replace("{tmp_path}", str(tmp_path)) for arg in case.cli_args]
    assert case.command_name in args, "the args must name the subcommand under test"
    exit_code = cli.main(args)
    assert exit_code == 0, "the dispatched command must exit cleanly"
    captured_args = called["args"]
    captured_kwargs = called["kwargs"]
    if case.command_module is bump_command:
        _assert_bump_call(captured_args, captured_kwargs, tmp_path, case)
    else:
        _assert_publish_call(captured_args, workspace_graph, tmp_path)
    captured = capsys.readouterr()
    assert case.return_value in captured.out, (
        "the command summary must be printed to stdout"
    )


def _assert_bump_call(
    captured_args: tuple[object, ...],
    captured_kwargs: dict[str, typ.Any],
    tmp_path: Path,
    case: CommandDispatchCase,
) -> None:
    """Assert the bump dispatch arguments and options."""
    workspace_root_arg, version_arg = captured_args
    assert workspace_root_arg == tmp_path.resolve(), (
        "bump must receive the resolved workspace root"
    )
    assert version_arg == case.expected_version, (
        "bump must receive the requested version"
    )
    options = captured_kwargs["options"]
    assert isinstance(options, bump_command.BumpOptions), (
        "the dispatched options must be BumpOptions"
    )
    assert isinstance(options.configuration, config_module.LadingConfig), (
        "the bump configuration must be a LadingConfig"
    )
    assert options.workspace is None, (
        "the CLI must not preload the bump workspace: bump.run discovers it "
        "inside the Cargo trust decision"
    )
    assert options.dry_run is False, "a plain bump must not be a dry run"


def _assert_publish_call(
    captured_args: tuple[object, ...],
    workspace_graph: object,
    tmp_path: Path,
) -> None:
    """Assert the publish dispatch arguments."""
    workspace_root_arg, configuration, workspace_model = captured_args
    assert workspace_root_arg == tmp_path.resolve(), (
        "publish must receive the resolved workspace root"
    )
    assert isinstance(configuration, config_module.LadingConfig), (
        "publish must receive a LadingConfig"
    )
    assert configuration.publish.strip_patches == "all", (
        "publish must receive the loaded configuration"
    )
    assert workspace_model is workspace_graph, (
        "the command must receive the loaded workspace"
    )


def test_main_handles_missing_subcommand(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Return an error when no subcommand is provided."""
    exit_code = cli.main([])
    assert exit_code == 2, "a missing subcommand must exit with code 2"
    captured = capsys.readouterr()
    assert "Usage" in captured.out, "the usage message must be printed"


@pytest.mark.usefixtures("minimal_config")
def test_main_handles_invalid_subcommand(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Report an error when the subcommand is unknown."""
    chdir_for_test(monkeypatch, tmp_path)
    exit_code = cli.main(["invalid"])
    assert exit_code != 0, "an unknown subcommand must fail"
    captured = capsys.readouterr()
    # Cyclopts writes parse diagnostics to its error console, which is stderr.
    # Asserting on the normalized stderr keeps the message contract without
    # depending on Rich's panel width or colour.
    assert "Unknown command" in normalize_diagnostic(captured.err), (
        "the unknown-command error must be printed to stderr"
    )
    assert "Unknown command" not in captured.out, (
        "a diagnostic must not be written to stdout"
    )


@dc.dataclass(frozen=True, slots=True)
class _LogLevelCase:
    """One ``LADING_LOG_LEVEL`` input and the sentinel visibility it implies."""

    env_value: str | None
    sentinel_visible: bool


_LOG_LEVEL_CASES = (
    pytest.param(_LogLevelCase(None, sentinel_visible=True), id="default-info"),
    pytest.param(_LogLevelCase("INFO", sentinel_visible=True), id="explicit-info"),
    pytest.param(_LogLevelCase("WARNING", sentinel_visible=False), id="suppress-info"),
)


def _fake_publish_run(
    workspace_root: Path,
    configuration: object,
    workspace_model: object,
    *,
    options: object | None = None,
) -> str:
    """Stand in for ``publish.run`` and emit one INFO and one WARNING record."""
    del workspace_root, configuration, workspace_model, options
    logger = logging.getLogger("lading.commands.publish")
    logger.info("Sentinel command log")
    logger.warning("Elevated sentinel command log")
    return "done"


def _assert_log_level_visibility(
    capsys: pytest.CaptureFixture[str], case: _LogLevelCase
) -> None:
    """Assert the INFO sentinel follows the case, while the WARNING always shows."""
    sentinel = "Sentinel command log"
    elevated = "Elevated sentinel command log"
    captured = capsys.readouterr()
    if case.sentinel_visible:
        assert sentinel in captured.err, "the info log must be emitted at INFO level"
    else:
        assert sentinel not in captured.err, "the info log must stay hidden below INFO"
    assert elevated in captured.err, "the warning log must always be emitted"


@pytest.mark.usefixtures("minimal_config")
@pytest.mark.parametrize("case", _LOG_LEVEL_CASES)
def test_main_emits_publish_command_logs(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case: _LogLevelCase,
) -> None:
    """Ensure publish logging honours ``LADING_LOG_LEVEL``."""
    workspace_graph = make_workspace(tmp_path.resolve())
    monkeypatch.setattr(publish_command, "run", _fake_publish_run)
    monkeypatch.setattr(cli, "load_workspace", lambda _: workspace_graph)

    with preserve_root_logger():
        if case.env_value is None:
            monkeypatch.delenv(cli.LOG_LEVEL_ENV_VAR, raising=False)
        else:
            monkeypatch.setenv(cli.LOG_LEVEL_ENV_VAR, case.env_value)

        exit_code = cli.main(["publish", "--workspace-root", str(tmp_path)])
        assert exit_code == 0, "the publish invocation must exit cleanly"

    _assert_log_level_visibility(capsys, case)


def test_main_uses_defaults_when_configuration_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """CLI commands fall back to default configuration when no file exists."""
    captured: dict[str, typ.Any] = {}

    def fake_run(
        workspace_root: Path,
        version: str,
        *,
        options: bump_command.BumpOptions,
    ) -> str:
        """Record the bump's root, version, and options, then return ok."""
        captured["workspace_root"] = workspace_root
        captured["version"] = version
        captured["options"] = options
        return "ok"

    monkeypatch.setattr(bump_command, "run", fake_run)
    exit_code = cli.main(["bump", "1.2.3", "--workspace-root", str(tmp_path)])

    assert exit_code == 0, "the bump invocation must exit cleanly"
    assert captured["workspace_root"] == tmp_path.resolve(), (
        "bump must receive the resolved workspace root"
    )
    assert captured["version"] == "1.2.3", "bump must receive the requested version"
    options = typ.cast("bump_command.BumpOptions", captured["options"])
    assert options.configuration == config_module.LadingConfig(), (
        "a missing configuration must fall back to defaults"
    )


@pytest.mark.usefixtures("minimal_config")
def test_main_rejects_invalid_log_level(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Invalid ``LADING_LOG_LEVEL`` should abort early with a clear message."""
    workspace_graph = make_workspace(tmp_path.resolve())
    monkeypatch.setenv(cli.LOG_LEVEL_ENV_VAR, "not-a-level")
    monkeypatch.setattr(cli, "load_workspace", lambda _: workspace_graph)

    with preserve_root_logger(), pytest.raises(SystemExit) as excinfo:
        cli.main(["publish", "--workspace-root", str(tmp_path)])

    assert cli.LOG_LEVEL_ENV_VAR in str(excinfo.value), (
        "the error must name the log-level environment variable"
    )


@dc.dataclass(frozen=True, slots=True)
class _DispatchOutcomeCase:
    """One ``cli.app`` outcome and the exit status and streams it must produce."""

    app_outcome: object
    expected_status: int
    expected_stdout: str
    expected_stderr: str


_DISPATCH_OUTCOME_CASES = (
    pytest.param(
        _DispatchOutcomeCase(None, 0, "", ""),
        id="none-return",
    ),
    pytest.param(
        _DispatchOutcomeCase(0, 0, "", ""),
        id="zero-return",
    ),
    pytest.param(
        _DispatchOutcomeCase(7, 7, "", ""),
        id="nonzero-return",
    ),
    pytest.param(
        _DispatchOutcomeCase(
            app_outcome=True,
            expected_status=0,
            expected_stdout="",
            expected_stderr="",
        ),
        id="true-return",
    ),
    pytest.param(
        _DispatchOutcomeCase(
            app_outcome=False,
            expected_status=1,
            expected_stdout="",
            expected_stderr="",
        ),
        id="false-return",
    ),
    pytest.param(
        _DispatchOutcomeCase("summary", 0, "summary\n", ""),
        id="string-return",
    ),
    pytest.param(
        _DispatchOutcomeCase(SystemExit(None), 0, "", ""),
        id="exit-none",
    ),
    pytest.param(
        _DispatchOutcomeCase(SystemExit(0), 0, "", ""),
        id="exit-zero",
    ),
    pytest.param(
        _DispatchOutcomeCase(SystemExit(7), 7, "", ""),
        id="exit-nonzero",
    ),
    pytest.param(
        _DispatchOutcomeCase(SystemExit("failure"), 1, "", "failure\n"),
        id="exit-message",
    ),
)


@pytest.mark.parametrize("case", _DISPATCH_OUTCOME_CASES)
def test_dispatch_and_print_owns_results_and_exit_codes(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    case: _DispatchOutcomeCase,
) -> None:
    """``_dispatch_and_print`` is the only owner of printing and exit codes.

    Cyclopts is configured with ``result_action="return_value"``, so the app
    hands back the raw command result and never prints it. This matrix pins
    the translation the dispatcher performs: a string is printed once to
    stdout, an integer becomes the exit status, a boolean maps to success when
    true and failure when false, and a ``SystemExit`` carrying a message is
    reported on stderr with status 1.
    """
    calls: list[tuple[str, ...]] = []

    def fake_app(tokens: cabc.Sequence[str]) -> object:
        """Record the tokens and return or raise the case's app outcome."""
        calls.append(tuple(tokens))
        outcome = case.app_outcome
        if isinstance(outcome, SystemExit):
            raise outcome
        return outcome

    monkeypatch.setattr(cli_entrypoint, "app", fake_app)
    tokens = ("bump", "1.2.3")

    status = cli._dispatch_and_print(tokens)

    assert status == case.expected_status, "the dispatcher must map the outcome"
    captured = capsys.readouterr()
    assert captured.out == case.expected_stdout, (
        "the dispatcher must print a string result exactly once, unwrapped"
    )
    assert captured.err == case.expected_stderr, (
        "the dispatcher must report a message-carrying exit on stderr"
    )
    assert calls == [tokens], "the app must be called once with the supplied tokens"
