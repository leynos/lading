"""Credential paths and logging parity for the redacting runner."""

import logging
import sys
import typing as typ
from pathlib import Path

import pytest

from lading import cli, cli_environment, cli_redaction
from lading.commands import publish_execution
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_preflight import _PreflightCommandContext
from lading.runtime import CaptureControls, subprocess_runner
from lading.runtime.credentials import CredentialFileFailure, read_credential_files
from lading.runtime.redacting_runner import redacting_runner
from lading.utils.redaction import REDACTED
from lading.utils.secret_scope import SecretScope

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_FROM_FILE = "file-credential-9f8e7d6c5b4a"
_FROM_NAMED = "named-credential-1a2b3c4d5e6f"
_FROM_OVERRIDE = "override-credential-0a1b2c3d4e5f"


def _echoing(value: str) -> list[str]:
    """Return a command that prints ``value`` to stdout."""
    return [sys.executable, "-c", f"print({value!r})"]


def _write_credentials(home: Path, name: str, text: str) -> None:
    """Write a Cargo credentials file under ``home``."""
    home.mkdir(parents=True, exist_ok=True)
    (home / name).write_text(text, encoding="utf-8")


def test_credentials_file_tokens_are_found_in_both_names(tmp_path: Path) -> None:
    """``registry.token`` and ``registries.<name>.token`` are collected."""
    _write_credentials(
        tmp_path, "credentials.toml", f'[registry]\ntoken = "{_FROM_FILE}"\n'
    )
    _write_credentials(
        tmp_path, "credentials", f'[registries.internal]\ntoken = "{_FROM_NAMED}"\n'
    )

    assert read_credential_files(tmp_path).tokens == tuple(
        sorted((_FROM_FILE, _FROM_NAMED), key=lambda value: (-len(value), value))
    ), "tokens from both file names must be collected"


def test_malformed_credentials_are_returned_without_contents(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A malformed file yields a typed result without logging or quoting it."""
    _write_credentials(tmp_path, "credentials.toml", f'token = "{_FROM_FILE}\n[oops')

    result = read_credential_files(tmp_path)

    assert not result.tokens, "a malformed file contributes no tokens"
    assert result.failures == (
        CredentialFileFailure(tmp_path / "credentials.toml", "TOMLDecodeError"),
    ), "the failure must identify the file and reason"
    assert not caplog.records, "the reader must leave reporting to its caller"
    assert _FROM_FILE not in repr(result), "the result contains no file excerpts"


@pytest.mark.parametrize(
    ("method_name", "error"), [("stat", PermissionError), ("read_text", OSError)]
)
def test_credential_read_preserves_inspection_and_read_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    method_name: str,
    error: type[OSError],
) -> None:
    """Report both inaccessible paths and read failures to the caller."""
    path = tmp_path / "credentials.toml"
    path.touch()
    original = getattr(Path, method_name)

    def fail_on_credentials(candidate: Path, *args: object, **kwargs: object) -> object:
        """Inject an I/O failure for only this fixture's credentials file."""
        if candidate == path:
            raise error
        return original(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, method_name, fail_on_credentials)
    result = read_credential_files(tmp_path)

    assert result.failures == (CredentialFileFailure(path, error.__name__),), (
        "the result must preserve why the credential file could not be read"
    )
    assert not result.tokens, "read failures contribute no tokens"


def test_missing_home_or_file_contributes_nothing(tmp_path: Path) -> None:
    """Treat missing paths as absence."""
    for home in (None, tmp_path):
        result = read_credential_files(home)
        assert not result.tokens, "missing files contribute no tokens"
        assert not result.failures, "missing files are expected"


def test_composition_root_collects_environment_and_file_tokens(tmp_path: Path) -> None:
    """The resolved Cargo environment carries every known token value."""
    _write_credentials(
        tmp_path, "credentials.toml", f'[registry]\ntoken = "{_FROM_FILE}"\n'
    )

    environment, failures = cli_environment.read_cargo_environment({
        "CARGO_HOME": str(tmp_path),
        "CARGO_REGISTRY_TOKEN": _FROM_OVERRIDE,
        "CARGO_REGISTRY_DEFAULT": "crates-io",
    })

    assert set(environment.secrets) == {_FROM_FILE, _FROM_OVERRIDE}, (
        "both the environment and the credentials file must be collected"
    )
    assert environment.default_registry == "crates-io", "the registry must be read"
    assert environment.cargo_home == tmp_path, "CARGO_HOME must be honoured"
    assert not failures, "readable credentials should have no failures"


def test_credentials_file_value_is_hidden_from_relayed_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A value only the credentials file knew about is redacted from a child."""
    _write_credentials(
        tmp_path, "credentials.toml", f'[registry]\ntoken = "{_FROM_FILE}"\n'
    )
    environment, failures = cli_environment.read_cargo_environment({
        "CARGO_HOME": str(tmp_path)
    })

    assert not failures, "readable credentials should have no failures"
    redacting_runner(SecretScope(environment.secrets))(_echoing(_FROM_FILE))

    assert _FROM_FILE not in capsys.readouterr().out, (
        "the credentials-file value must be hidden from the relay"
    )


def test_override_supplied_token_is_hidden_without_any_ambient_value(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A pre-flight override token needs no matching process environment."""
    runner = redacting_runner(SecretScope())

    runner(
        _echoing(_FROM_OVERRIDE),
        env={"CARGO_REGISTRIES_INTERNAL_TOKEN": _FROM_OVERRIDE},
    )

    shown = capsys.readouterr().out
    assert _FROM_OVERRIDE not in shown, "the override's value must be hidden"
    assert REDACTED in shown, "and its place must show the redaction"


def test_digest_checked_runs_always_select_the_redacting_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no token yet, digests still select redaction; ordinary runs do not."""
    monkeypatch.delenv("LADING_USE_CMD_MOX_STUB", raising=False)
    monkeypatch.delenv("CARGO_REGISTRY_TOKEN", raising=False)

    assert cli._select_runner(SecretScope()) is not subprocess_runner, (
        "an expectation run must always redact"
    )
    assert cli._select_runner() is subprocess_runner, "an ordinary run is untouched"


def test_programmatic_default_runner_redacts_when_digests_are_expected(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``publish.run`` wraps its own default runner without reading the environment."""
    environment = CargoEnvironment(None, None, (_FROM_NAMED,))

    publish_execution.command_runner(
        SecretScope(environment.secrets), environment.command_home, None
    )(_echoing(_FROM_NAMED))

    assert _FROM_NAMED not in capsys.readouterr().out, (
        "the default runner must hide the secret from the relay"
    )
    assert publish_execution.command_runner(None, None, None) is (
        publish_execution.invoke
    ), "without digests the default runner is unchanged"


def test_redacting_and_plain_runners_log_the_same_command(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Redaction must not change the ``Running external command`` line."""
    caplog.set_level(logging.DEBUG, logger="lading.runtime.subprocess_runner")
    command = [sys.executable, "-c", "print('hello')"]
    env = {"PATH": "/usr/bin", "CARGO_REGISTRY_TOKEN": _FROM_OVERRIDE}

    def logged(runner: cabc.Callable[..., object]) -> list[str]:
        """Return the runtime logger's messages for one run of ``command``."""
        caplog.clear()
        runner(command, env=env, controls=CaptureControls(echo_stdout=False))
        return [
            record.getMessage()
            for record in caplog.records
            if record.name == "lading.runtime.subprocess_runner"
        ]

    plain = logged(subprocess_runner)
    redacted = logged(redacting_runner(SecretScope((_FROM_FILE,))))

    assert redacted == plain, "both runners must log the same lines"
    assert any(line.startswith("Running external command") for line in redacted), (
        "the command line must be logged"
    )
    assert _FROM_OVERRIDE not in "".join(redacted), "the environment stays masked"


def test_longest_secret_wins_when_groups_are_combined(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A token in ``env`` that contains a known secret is replaced whole."""
    context = _PreflightCommandContext(
        runner=redacting_runner(SecretScope()),
        env={"CARGO_REGISTRY_TOKEN": "abcdef"},
        scope=SecretScope(("abc",)),
    )

    redacting_runner(SecretScope(("abc",)))(
        _echoing("abcdef"), env={"CARGO_REGISTRY_TOKEN": "abcdef"}
    )

    assert context.hidden() == ("abcdef", "abc"), "longest first, deduplicated"
    assert capsys.readouterr().out == f"{REDACTED}\n", "the whole token is hidden"


def test_the_logged_working_directory_hides_the_secret(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A token in the working directory's path is scrubbed from the log only."""
    caplog.set_level(logging.INFO, logger="lading.runtime.subprocess_runner")
    workdir = tmp_path / f"work-{_FROM_NAMED}"
    workdir.mkdir()
    script = [sys.executable, "-c", "import os;print(os.getcwd())"]

    _code, stdout, _stderr = redacting_runner(SecretScope((_FROM_NAMED,)))(
        script, cwd=workdir, controls=CaptureControls(echo_stdout=False)
    )

    assert _FROM_NAMED not in caplog.text, "the logged cwd must be scrubbed"
    assert "Running external command" in caplog.text, "the command must still be logged"
    assert str(workdir.resolve()) in stdout, "the process must have run in the real cwd"


@pytest.mark.parametrize(
    ("configured", "command_env"),
    [
        ((_FROM_FILE,), {}),
        ((), {"CARGO_REGISTRY_TOKEN": _FROM_FILE}),
    ],
    ids=["configured_secret", "command_environment_secret"],
)
def test_credentials_file_warning_hides_known_secrets_in_its_path(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    configured: tuple[str, ...],
    command_env: dict[str, str],
) -> None:
    """A home named after a known token is hidden, outside any open scope."""
    caplog.set_level(logging.WARNING)
    home = tmp_path / f"home-{_FROM_FILE}"
    _write_credentials(home, "credentials.toml", "[oops")

    redacting_runner(SecretScope(configured))(
        _echoing("done"), env={**command_env, "CARGO_HOME": str(home)}
    )

    assert "Ignoring unreadable Cargo credentials file" in caplog.text, (
        "the unreadable file must still be reported"
    )
    assert _FROM_FILE not in caplog.text, "the warning must hide the token"
    assert REDACTED in caplog.text, "and show the redaction in its place"


def test_credential_warning_is_emitted_after_reading_both_files(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Warn about malformed credentials with the combined redaction set."""
    known = "synthetic-environment-value"
    collected = "synthetic-stored-value"
    home = tmp_path / known / collected
    _write_credentials(home, "credentials", "[malformed")
    _write_credentials(home, "credentials.toml", f'[registry]\ntoken = "{collected}"\n')

    with cli_redaction.protected_environment({
        "CARGO_HOME": str(home),
        "CARGO_REGISTRY_TOKEN": known,
    }) as checked:
        assert set(checked.environment.secrets) == {known, collected}, (
            "the readable file must still contribute its token"
        )
    hidden_path = Path(REDACTED, REDACTED, "credentials")
    assert str(hidden_path) in caplog.text, (
        "the warning should identify the file with both values hidden"
    )


def test_auxiliary_context_reads_values_learned_after_it_was_created() -> None:
    """Collect diagnostics with the current scope, including inherited values."""
    parent = SecretScope((_FROM_NAMED,))
    child = SecretScope(parent=parent)
    context = _PreflightCommandContext(redacting_runner(parent), env=None, scope=child)
    parent.hide((_FROM_FILE,))

    assert set(context.hidden()) == {_FROM_FILE, _FROM_NAMED}, (
        "a diagnostic must use the latest values in the scope"
    )


def test_checked_discovery_uses_a_falsey_runner_override() -> None:
    """A callable override can define false truthiness and still be supplied."""

    class _FalseyRunner:
        """Record a harmless discovery invocation without running Cargo."""

        def __init__(self) -> None:
            """Start with no observed command."""
            self.observed: tuple[str, ...] | None = None

        def __bool__(self) -> bool:
            """Report false truthiness independently of whether the runner exists."""
            return False

        def __call__(
            self, command: cabc.Sequence[str], **_kwargs: object
        ) -> tuple[int, str, str]:
            """Capture the command the checked discovery uses."""
            self.observed = tuple(command)
            return (0, "", "")

    override = _FalseyRunner()
    runner = publish_execution.discovery_runner(SecretScope(), None, override)
    assert runner is override, "an explicit callable takes precedence"
    runner(("cargo", "metadata", "--locked"))
    assert override.observed == ("cargo", "metadata", "--locked"), (
        "use the supplied runner"
    )
