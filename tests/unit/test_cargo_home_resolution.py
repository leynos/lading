"""Check Cargo home selection with platform and environment inputs."""

import functools
import typing as typ
from pathlib import Path

import pytest

from lading.runtime import redacting_runner as runner_module
from lading.runtime.redacting_runner import invocation_cargo_home, redacting_runner
from lading.utils.secret_scope import SecretScope

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.runtime.subprocess_runner import SubprocessContext


@pytest.mark.parametrize(
    ("is_windows", "environment", "home"),
    [
        (False, {"HOME": ""}, ".cargo"),
        (False, {"HOME": "account"}, "account/.cargo"),
        (False, {"USERPROFILE": "ignored"}, "entry/.cargo"),
        (True, {"userprofile": "profile", "HOME": "ignored"}, "profile/.cargo"),
        (True, {"USERPROFILE": "", "HOME": "ignored"}, "entry/.cargo"),
        (True, {"cargo_home": "explicit", "USERPROFILE": "profile"}, "explicit"),
    ],
)
def test_cargo_home_respects_child_platform_and_working_directory(
    tmp_path: Path, *, is_windows: bool, environment: dict[str, str], home: str
) -> None:
    """Resolve each platform's variable and keep Cargo's relative semantics."""
    actual = invocation_cargo_home(
        Path("entry") / ".cargo", tmp_path, environment, is_windows=is_windows
    )

    assert actual == tmp_path / home, "the effective Cargo home must match its inputs"


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(({"HOME": ""}, ".cargo", False), id="unix-empty-home"),
        pytest.param(
            ({"USERPROFILE": "profile"}, "profile/.cargo", True),
            id="windows-profile",
        ),
    ],
)
def test_runner_loads_selected_credentials_before_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[dict[str, str], str, bool],
) -> None:
    """Load the credential source into the relay context before spawning."""
    environment, home, is_windows = case
    marker = "synthetic-display-marker"
    selected = functools.partial(invocation_cargo_home, is_windows=is_windows)

    def read_credentials(
        path: Path | None, *, secrets: cabc.Sequence[str]
    ) -> tuple[str, ...]:
        """Supply a harmless stand-in for the selected file's token."""
        assert path == tmp_path / home, "the runner must read the child's Cargo home"
        assert not secrets, "this case starts with an empty redaction set"
        return (marker,)

    def run_logged(
        command: cabc.Sequence[str], context: SubprocessContext
    ) -> tuple[int, str, str]:
        """Check the spawn inputs and return an innocuous result."""
        assert context.secrets == (marker,), "the relay must receive the new value"
        return 0, "ordinary output", ""

    monkeypatch.setattr(runner_module, "invocation_cargo_home", selected)
    monkeypatch.setattr(runner_module, "credential_file_tokens", read_credentials)
    monkeypatch.setattr(runner_module, "run_logged", run_logged)

    runner = redacting_runner(SecretScope(), cargo_home=Path("entry") / ".cargo")
    assert runner(("cargo", "metadata"), cwd=tmp_path, env=environment) == (
        0,
        "ordinary output",
        "",
    ), "the wrapped runner keeps the result unchanged"
