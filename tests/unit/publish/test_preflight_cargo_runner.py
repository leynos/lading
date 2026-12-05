"""Unit tests for the low-level _run_cargo_preflight helper."""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_preflight

from .conftest import _real_preflight

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from lading.runtime import CaptureControls


def test_run_cargo_preflight_raises_on_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Non-zero command results are converted into preflight errors."""

    def failing_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return a failing result whose stdout names the artefact path."""
        assert cwd == tmp_path, "cargo pre-flight must run in the workspace root"
        assert command[0] == "cargo", "pre-flight commands must be cargo invocations"
        return 1, "", "boom"

    with pytest.raises(publish_preflight.PublishPreflightError) as excinfo:
        publish_preflight._run_cargo_preflight(
            tmp_path,
            "check",
            runner=failing_runner,
            options=publish_preflight._CargoPreflightOptions(
                extra_args=("--workspace",)
            ),
        )

    message = str(excinfo.value)
    assert "cargo check" in message, (
        "the pre-flight error must name the failing cargo subcommand"
    )
    assert "boom" in message, "the pre-flight error must surface cargo's stderr"


@dc.dataclass(frozen=True, slots=True)
class _PreflightFailureCase:
    """Inputs for a single cargo-preflight failure-message snapshot."""

    subcommand: typ.Literal["check", "test"]
    exit_code: int
    stderr: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _PreflightFailureCase("check", 101, "error: linker failed\n"),
            id="check_with_detail",
        ),
        pytest.param(
            _PreflightFailureCase("test", 7, ""),
            id="test_without_detail",
        ),
    ],
)
def test_run_cargo_preflight_failure_message_snapshot(
    tmp_path: Path,
    snapshot: SnapshotAssertion,
    case: _PreflightFailureCase,
) -> None:
    """Pin the operator-facing message raised when cargo pre-flight fails.

    Issue #102 routed this message through ``lading.utils.process.with_detail``;
    the snapshot guards against the extraction silently changing the text.
    """

    def failing_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return a failing result whose stdout names the artefact path."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        return case.exit_code, "", case.stderr

    with pytest.raises(publish_preflight.PublishPreflightError) as excinfo:
        publish_preflight._run_cargo_preflight(
            tmp_path,
            case.subcommand,
            runner=failing_runner,
            options=publish_preflight._CargoPreflightOptions(
                extra_args=("--workspace",)
            ),
        )

    assert str(excinfo.value) == snapshot(), (
        "the operator-facing pre-flight failure message must not drift"
    )


@dc.dataclass(frozen=True, slots=True)
class _RunCargoPreflightCase:
    """Parameters for a single cargo-preflight argument-construction scenario."""

    options: publish_preflight._CargoPreflightOptions
    expected_tail: tuple[str, ...]


def _run_and_record_cargo_preflight(
    workspace_root: Path,
    subcommand: typ.Literal["check", "test"],
    options: publish_preflight._CargoPreflightOptions,
) -> tuple[str, ...]:
    """Run cargo preflight and return the command it invoked for the workspace."""
    recorded: list[tuple[str, ...]] = []

    def recording_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the command tuple and return success for every invocation."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        recorded.append(tuple(command))
        return 0, "", ""

    publish_preflight._run_cargo_preflight(
        workspace_root,
        subcommand,
        runner=recording_runner,
        options=options,
    )

    assert len(recorded) == 1, f"Expected 1 recorded command, got {len(recorded)}"
    return recorded.pop()


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param(
            _RunCargoPreflightCase(
                options=publish_preflight._CargoPreflightOptions(
                    extra_args=("--workspace", "--all-targets"),
                    test_excludes=(" alpha ", "", "beta"),
                ),
                expected_tail=("--exclude", "alpha", "--exclude", "beta"),
            ),
            id="test_excludes",
        ),
        pytest.param(
            _RunCargoPreflightCase(
                options=publish_preflight._CargoPreflightOptions(
                    extra_args=("--workspace", "--all-targets"),
                    test_excludes=["", "   ", "\t", "\n"],
                ),
                expected_tail=(),
            ),
            id="blank_test_excludes",
        ),
        pytest.param(
            _RunCargoPreflightCase(
                options=publish_preflight._CargoPreflightOptions(
                    extra_args=("--workspace", "--all-targets"),
                    unit_tests_only=True,
                ),
                expected_tail=("--lib", "--bins"),
            ),
            id="unit_tests_only",
        ),
        pytest.param(
            _RunCargoPreflightCase(
                options=publish_preflight._CargoPreflightOptions(
                    extra_args=("--workspace", "--all-targets"),
                    test_excludes=["slow-integration"],
                    unit_tests_only=True,
                ),
                expected_tail=(
                    "--exclude",
                    "slow-integration",
                    "--lib",
                    "--bins",
                ),
            ),
            id="test_excludes_with_unit_tests_only",
        ),
        pytest.param(
            _RunCargoPreflightCase(
                options=publish_preflight._CargoPreflightOptions(
                    extra_args=("--workspace", "--all-targets"),
                    unit_tests_only=False,
                ),
                expected_tail=(),
            ),
            id="unit_tests_only_false",
        ),
    ],
)
def test_run_cargo_preflight_command_arguments(
    tmp_path: Path, scenario: _RunCargoPreflightCase
) -> None:
    """Cargo preflight constructs correct arguments for each option combination."""
    command = _run_and_record_cargo_preflight(tmp_path, "test", scenario.options)
    assert command[:4] == ("cargo", "test", "--workspace", "--all-targets"), (
        f"Unexpected command prefix: {command[:4]}"
    )
    assert command[4:] == scenario.expected_tail, (
        f"Unexpected command tail: {command[4:]!r}, expected {scenario.expected_tail!r}"
    )


def test_compiletest_diagnostic_details(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Failing cargo test pre-flight lists stderr artefacts with tail output."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    artefact = tmp_path / "ui.stderr"
    artefact.write_text("line1\nline2\nline3\n", encoding="utf-8")

    def failing_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return a failing result whose stdout names the artefact path."""
        return 1, f"diff at {artefact}", ""

    options = publish_preflight._CargoPreflightOptions(
        extra_args=("--workspace",),
        env={},
        diagnostics_tail_lines=2,
    )
    with pytest.raises(publish_preflight.PublishPreflightError) as excinfo:
        publish_preflight._run_cargo_preflight(
            tmp_path,
            "test",
            runner=failing_runner,
            options=options,
        )

    message = str(excinfo.value)
    assert str(artefact) in message, (
        "the diagnostic error must name the failing stderr artefact"
    )
    assert "line2" in message, (
        "the diagnostic error must include the last two stderr lines"
    )
    assert "line3" in message, "the diagnostic error must include the final line"
