"""Check Cargo home selection with platform and environment inputs."""

import typing as typ
from pathlib import Path

import pytest

from lading.runtime import redacting_runner as runner_module
from lading.runtime.credentials import CredentialFileRead
from lading.runtime.redacting_runner import (
    CargoCredentialHomes,
    invocation_cargo_home,
    redacting_runner,
)
from lading.utils.secret_scope import SecretScope

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.runtime.subprocess_runner import SubprocessContext


@pytest.mark.parametrize(
    ("is_windows", "environment", "home"),
    [
        (False, {"HOME": ""}, "entry/.cargo"),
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
        pytest.param(
            ({"HOME": ""}, False, False, ("native", ".cargo")), id="explicit-empty"
        ),
        pytest.param((None, False, True, ("native", ".cargo")), id="inherited-empty"),
        pytest.param(
            ({"HOME": "", "CARGO_HOME": "specified"}, False, False, ("specified",)),
            id="explicit-cargo",
        ),
        pytest.param(
            ({"USERPROFILE": "profile"}, True, False, ("profile/.cargo",)),
            id="windows-profile",
        ),
    ],
)
def test_runner_loads_selected_credentials_before_start(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[dict[str, str] | None, bool, bool, tuple[str, ...]],
) -> None:
    """Load the selected credential sources before spawning."""
    environment, is_windows, inherited_legacy, expected = case
    seen: list[Path | None] = []
    marker = "synthetic-display-marker"

    def read_credentials(candidates: tuple[Path, ...]) -> CredentialFileRead:
        """Supply a harmless stand-in and record which paths were inspected."""
        seen.extend(candidates)
        return CredentialFileRead((marker,))

    def run_logged(
        command: cabc.Sequence[str], context: SubprocessContext
    ) -> tuple[int, str, str]:
        """Check the relay's redaction set before returning normal output."""
        assert context.secrets == (marker,), "the relay should receive the file value"
        return 0, "ordinary output", ""

    monkeypatch.setattr(runner_module, "read_credential_files", read_credentials)
    monkeypatch.setattr(runner_module, "run_logged", run_logged)
    homes = CargoCredentialHomes(
        Path("native" if inherited_legacy else "inherited"),
        account=Path("native"),
        inherited_legacy=inherited_legacy,
        is_windows=is_windows,
    )
    runner = redacting_runner(SecretScope(), cargo_home=homes)
    assert runner(("cargo", "metadata"), cwd=tmp_path, env=environment) == (
        0,
        "ordinary output",
        "",
    ), "the wrapped runner keeps the result unchanged"
    assert seen == [tmp_path / path for path in expected], (
        "inspect only applicable homes"
    )
