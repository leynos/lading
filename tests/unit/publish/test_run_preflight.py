"""Publish preflight execution test coverage."""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading.commands import (
    publish,
    publish_execution,
    publish_preflight,
)

from .conftest import (
    _real_preflight,
    make_config,
    make_crate,
    make_preflight_config,
    make_workspace,
)
from .preflight_test_utils import _extract_cargo_test_call, _setup_preflight_test

if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls


@dc.dataclass(frozen=True, slots=True)
class _ExcludeScenario:
    """Bundled parameters for a single exclude-normalization scenario."""

    configured_excludes: tuple[str, ...]
    expected_excludes: tuple[str, ...]
    unit_tests_only: bool = False
    id: str = ""


EXCLUDE_SCENARIOS = (
    _ExcludeScenario((), (), id="none"),
    _ExcludeScenario(("alpha", "beta"), ("alpha", "beta"), id="ordered"),
    _ExcludeScenario(("beta", "alpha"), ("alpha", "beta"), id="sorted"),
    _ExcludeScenario((" alpha ", "beta", "alpha"), ("alpha", "beta"), id="trimmed"),
    _ExcludeScenario(("", " ", "\t"), (), id="blank_entries"),
    _ExcludeScenario(
        (" \n", "\rbeta\t", "\talpha", "beta"),
        ("alpha", "beta"),
        id="whitespace_variants",
    ),
    _ExcludeScenario(
        ("gamma", "beta", "alpha"),
        ("alpha", "beta", "gamma"),
        id="unsorted",
    ),
    _ExcludeScenario(("beta", "beta", "beta"), ("beta",), id="deduplicated"),
    _ExcludeScenario(
        ("alpha", "alpha", " alpha ", "\talpha\t"),
        ("alpha",),
        id="duplicate_whitespace",
    ),
    _ExcludeScenario(("alpha", "", "beta"), ("alpha", "beta"), id="mixed_blank"),
)


def test_run_executes_preflight_checks_in_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Pre-flight commands run inside the resolved workspace root."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    configuration = make_config()

    calls: list[tuple[tuple[str, ...], Path | None]] = []

    def fake_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the invocation and return a successful result."""
        del env
        calls.append((tuple(command), cwd))
        return 0, "", ""

    monkeypatch.setattr(publish_execution, "invoke", fake_invoke)

    publish.run(
        root,
        configuration,
        workspace,
        options=publish.PublishOptions(allow_dirty=False),
    )

    assert (
        (
            "git",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=normal",
            "--ignore-submodules=none",
        ),
        root,
    ) in calls, "git cleanliness check should run in the workspace root"
    check_call = next(
        command
        for command in calls
        if command[0][0] == "cargo" and command[0][1] == "check"
    )
    test_call = next(
        command
        for command in calls
        if command[0][0] == "cargo" and command[0][1] == "test"
    )

    for command, cwd in (check_call, test_call):
        assert cwd == root, "preflight cargo command should run in the workspace root"
        assert command[2] == "--workspace", "preflight should target the workspace"
        assert command[3] == "--all-targets", "preflight should cover all targets"
        assert any(arg.startswith("--target-dir=") for arg in command[4:]), (
            "preflight should pin a dedicated target directory"
        )


# Run every exclude-normalization scenario in both ``unit_tests_only`` modes so
# the builder's exclude handling is verified to be identical regardless of the
# target-narrowing flag.
EXCLUDE_MODE_SCENARIOS = tuple(
    pytest.param(
        dc.replace(scenario, unit_tests_only=unit_tests_only),
        id=f"{scenario.id}-{'unit_only' if unit_tests_only else 'all_targets'}",
    )
    for scenario in EXCLUDE_SCENARIOS
    for unit_tests_only in (False, True)
)


@pytest.mark.parametrize("scenario", EXCLUDE_MODE_SCENARIOS)
def test_run_includes_preflight_test_excludes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scenario: _ExcludeScenario,
) -> None:
    """Configured exclusions match the builder output and cargo invocation."""
    configured_excludes = scenario.configured_excludes
    expected_excludes = scenario.expected_excludes
    unit_tests_only = scenario.unit_tests_only
    configuration = make_config(
        preflight=make_preflight_config(
            test_exclude=configured_excludes,
            unit_tests_only=unit_tests_only,
        )
    )
    root, _workspace, calls = _setup_preflight_test(
        monkeypatch, tmp_path, configuration
    )
    args, cwd = _extract_cargo_test_call(calls)
    assert cwd == root, "cargo test should run in the workspace root"
    arguments = list(args[2:])
    assert arguments[0] == "--workspace", "cargo test should target the workspace"
    include_all_targets = "--all-targets" in arguments
    assert include_all_targets == (not configuration.preflight.unit_tests_only), (
        "--all-targets should be present only outside unit-tests-only mode"
    )
    target_argument = next(
        value for value in arguments if value.startswith("--target-dir=")
    )
    target_dir = Path(target_argument.split("=", 1)[1])
    base_arguments = list(
        publish_preflight._compose_preflight_arguments(
            target_dir,
            include_all_targets=include_all_targets,
        )
    )
    options = publish_preflight._CargoPreflightOptions(
        extra_args=tuple(base_arguments),
        test_excludes=configured_excludes,
        unit_tests_only=configuration.preflight.unit_tests_only,
    )
    rebuilt_arguments = publish_preflight._build_test_arguments(
        list(base_arguments),
        options,
    )
    assert rebuilt_arguments == arguments, (
        "builder output should match the captured cargo invocation"
    )
    exclude_values = tuple(
        arguments[index + 1]
        for index, value in enumerate(arguments[:-1])
        if value == "--exclude"
    )
    assert exclude_values == expected_excludes, (
        "exclusions should be trimmed, deduplicated, and sorted"
    )
    if not expected_excludes:
        assert "--exclude" not in arguments, (
            "no --exclude flag should appear when there are no exclusions"
        )


def test_run_honours_preflight_unit_tests_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Unit-test-only preflight mode narrows cargo test targets."""
    configuration = make_config(preflight=make_preflight_config(unit_tests_only=True))
    root, _workspace, calls = _setup_preflight_test(
        monkeypatch, tmp_path, configuration
    )
    args, cwd = _extract_cargo_test_call(calls)
    assert cwd == root, "cargo test should run in the workspace root"
    assert args[2] == "--workspace", "cargo test should target the workspace"
    assert "--all-targets" not in args, "unit-tests-only mode should omit --all-targets"
    assert any(part.startswith("--target-dir=") for part in args[3:]), (
        "cargo test should pin a dedicated target directory"
    )
    assert "--lib" in args, "unit-tests-only mode should test libraries"
    assert "--bins" in args, "unit-tests-only mode should test binaries"
    assert "--exclude" not in args, "no exclusions were configured"
    lib_index = args.index("--lib")
    bins_index = args.index("--bins")
    assert bins_index == lib_index + 1, "--bins should immediately follow --lib"


def test_run_unit_tests_only_with_excludes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exclusions are still honoured when unit-tests-only mode is enabled."""
    configuration = make_config(
        preflight=make_preflight_config(
            unit_tests_only=True, test_exclude=("gamma", "alpha")
        )
    )
    root, _workspace, calls = _setup_preflight_test(
        monkeypatch,
        tmp_path,
        configuration,
        crate_names=("alpha", "beta", "gamma"),
    )
    args, cwd = _extract_cargo_test_call(calls)
    assert cwd == root, "cargo test should run in the workspace root"
    assert args[2] == "--workspace", "cargo test should target the workspace"
    assert "--all-targets" not in args, "unit-tests-only mode should omit --all-targets"
    assert "--lib" in args, "unit-tests-only mode should test libraries"
    assert "--bins" in args, "unit-tests-only mode should test binaries"
    assert args[-6:] == (
        "--exclude",
        "alpha",
        "--exclude",
        "gamma",
        "--lib",
        "--bins",
    ), "exclusions should be sorted and precede the --lib/--bins narrowing"


def test_dirty_workspace_allowed_by_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Publish skips git status when cleanliness enforcement is disabled."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    configuration = make_config()

    def skip_git_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail the test if any working-tree probe is invoked."""
        del cwd, env, controls
        normalized_cmd = tuple(command)
        # The guard issues `git status --porcelain=v1 -z ...` and the index
        # probes; matching the program and subcommand catches every one of
        # them, which an exact argv comparison would not.
        if normalized_cmd[:2] == ("git", "status"):
            message = "git status should be skipped by default"
            raise AssertionError(message)
        return 0, "", ""

    monkeypatch.setattr(publish_pipeline, "_invoke", skip_git_invoke)

    message = publish.run(root, configuration, workspace)

    assert message.startswith(f"Publish plan for {root}"), (
        "summary should lead with the publish plan header"
    )


def test_forbid_dirty_flag_enforces_cleanliness(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Explicit forbid-dirty option requires a clean git status."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    configuration = make_config()

    def dirty_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return dirty git output; succeed for all other commands."""
        del cwd, env
        if command[0] == "git":
            return 0, " M Cargo.toml\n", ""
        return 0, "", ""

    monkeypatch.setattr(publish_pipeline, "_invoke", dirty_invoke)

    with pytest.raises(publish.PublishPreflightError) as excinfo:
        publish.run(
            root,
            configuration,
            workspace,
            options=publish.PublishOptions(allow_dirty=False),
        )

    assert "uncommitted changes" in str(excinfo.value), (
        "forbid-dirty failure should mention uncommitted changes"
    )


@pytest.mark.parametrize(
    ("failing_subcommand", "expected_message"),
    [
        ("check", "cargo check"),
        ("test", "cargo test"),
    ],
    ids=["check_failure", "test_failure"],
)
def test_run_raises_when_preflight_cargo_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failing_subcommand: str,
    expected_message: str,
) -> None:
    """Non-zero cargo check/test aborts the publish command."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    configuration = make_config()

    def failing_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail the configured subcommand; succeed for all others."""
        del cwd, env
        if command[0] == "git":
            return 0, "", ""
        if len(command) > 1 and command[1] == failing_subcommand:
            return 1, "", expected_message
        return 0, "", ""

    monkeypatch.setattr(publish_execution, "invoke", failing_invoke)

    with pytest.raises(publish.PublishPreflightError) as excinfo:
        publish.run(root, configuration, workspace)

    message = str(excinfo.value)
    assert expected_message in message, "error should surface the cargo stderr"
    assert f"cargo {failing_subcommand}" in message, (
        "error should name the failing cargo subcommand"
    )
    assert "exit code 1" in message, "error should report the cargo exit code"
