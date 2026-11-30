"""Dirty-tree policy tests for the publish command."""

import collections.abc as cabc
import dataclasses as dc
import logging
from pathlib import Path

if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls

import pytest

from lading import workspace as workspace_module
from lading.commands import publish, publish_preflight

from .conftest import _real_preflight, make_config, make_crate, make_workspace


import typing as typ
from lading.commands.publish_skip import (
    SkipPreflightDecision,
    SkipPreflightSource,
)

"""Dirty-tree policy tests for the publish command."""
if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls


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
        """Fail the test if git status is invoked; succeed otherwise."""
        del cwd, env, controls
        normalized_cmd = tuple(command)
        if normalized_cmd[:2] == ("git", "status"):
            message = "git status should be skipped by default"
            raise AssertionError(message)
        return 0, "", ""

    message = publish.run(
        root,
        configuration,
        workspace,
        options=publish.PublishOptions(command_runner=skip_git_invoke),
    )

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
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        if command[0] == "git":
            return 0, " M Cargo.toml\0", ""
        return 0, "", ""

    with pytest.raises(publish.PublishPreflightError) as excinfo:
        publish.run(
            root,
            configuration,
            workspace,
            options=publish.PublishOptions(
                allow_dirty=False, command_runner=dirty_invoke
            ),
        )

    assert "uncommitted changes" in str(excinfo.value), (
        "forbid-dirty failure should mention uncommitted changes"
    )


_DIRTY_LIVE_WARNING = "Live publish is allowed from a dirty working tree"


def _clean_invoke(
    command: cabc.Sequence[str],
    *,
    cwd: Path | None = None,
    env: cabc.Mapping[str, str] | None = None,
    controls: CaptureControls | None = None,
) -> tuple[int, str, str]:
    """Report a clean tree and successful commands."""
    echo_stdout = True if controls is None else controls.echo_stdout
    del command, cwd, env, echo_stdout
    return 0, "", ""


@dc.dataclass(frozen=True, slots=True, kw_only=True)
class _DirtyWarningCase:
    """One mode and policy combination and its expected warning."""

    live: bool
    allow_dirty: bool
    expects_warning: bool


_DIRTY_WARNING_CASES = (
    pytest.param(
        _DirtyWarningCase(live=True, allow_dirty=True, expects_warning=True),
        id="live-opt-out",
    ),
    pytest.param(
        _DirtyWarningCase(live=False, allow_dirty=True, expects_warning=False),
        id="dry-run-default",
    ),
    pytest.param(
        _DirtyWarningCase(live=True, allow_dirty=False, expects_warning=False),
        id="live-forbid",
    ),
)


@pytest.mark.parametrize("case", _DIRTY_WARNING_CASES)
def test_dirty_live_warning_follows_mode_and_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    case: _DirtyWarningCase,
) -> None:
    """Only a live publish that allows a dirty tree is warned about."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    configuration = make_config()

    with caplog.at_level(logging.WARNING, logger=publish.LOGGER.name):
        publish.run(
            root,
            configuration,
            workspace,
            options=publish.PublishOptions(
                allow_dirty=case.allow_dirty,
                live=case.live,
                command_runner=_clean_invoke,
            ),
        )

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and _DIRTY_LIVE_WARNING in record.getMessage()
    ]
    assert bool(warnings) is case.expects_warning, (
        f"live={case.live!r} allow_dirty={case.allow_dirty!r} "
        f"produced warnings: {warnings}"
    )
    if case.expects_warning:
        assert "--allow-dirty" in warnings[0], (
            "the warning should name the flag Cargo receives"
        )
        assert "may not match any commit" in warnings[0], (
            "the warning should explain the irreversibility risk"
        )


def test_skipping_the_preflight_does_not_silence_the_guard(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A pre-flight skip must not turn a dirty live publish into a success.

    The guard is what makes ``--forbid-dirty`` mean anything. It lives in the
    publish coordinator rather than in the pre-flight, so ``--skip-preflight``
    cannot bypass it.
    """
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
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        if command[0] == "git":
            return 0, " M Cargo.toml\0", ""
        return 0, "", ""

    monkeypatch.setattr(publish_pipeline, "_invoke", dirty_invoke)

    with pytest.raises(publish.PublishPreflightError, match="uncommitted changes"):
        publish.run(
            root,
            configuration,
            workspace,
            options=publish.PublishOptions(
                allow_dirty=False,
                skip_preflight=SkipPreflightDecision(
                    skip=True, source=SkipPreflightSource.COMMAND_LINE
                ),
            ),
        )


def test_working_tree_guard_runs_before_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The guard is the first publish stage and precedes cargo check."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    calls: list[tuple[str, ...]] = []

    def recording_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record each invocation and report success."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        calls.append(tuple(command))
        return 0, "", ""

    publish.run(
        root,
        make_config(),
        workspace,
        options=publish.PublishOptions(
            allow_dirty=False, command_runner=recording_invoke
        ),
    )

    assert calls[0] == (
        "git",
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=normal",
        "--ignore-submodules=none",
    ), "the working-tree guard must be the first command"
    check_index = next(
        index
        for index, command in enumerate(calls)
        if command[:2] == ("cargo", "check")
    )
    assert check_index > 0, "the pre-flight cargo check must follow the guard"


def test_aux_build_mutation_is_rejected_before_staging(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A second guard catches tracked files rewritten by auxiliary builds."""
    monkeypatch.setattr(
        publish_preflight, "_run_preflight_checks", lambda *_args, **_kwargs: None
    )
    root = tmp_path / "workspace"
    root.mkdir()
    workspace = make_workspace(root, make_crate(root, "alpha"))
    statuses = iter(("", " M generated.rs\0"))
    calls: list[tuple[str, ...]] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return a clean first status and a dirty post-preflight status."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        recorded = tuple(command)
        calls.append(recorded)
        if recorded[:2] == ("git", "status"):
            return 0, next(statuses), ""
        return 0, "", ""

    with pytest.raises(publish.PublishPreflightError, match="uncommitted changes"):
        publish.run(
            root,
            make_config(),
            workspace,
            options=publish.PublishOptions(allow_dirty=False, command_runner=runner),
        )

    status_calls = [command for command in calls if command[:2] == ("git", "status")]
    assert len(status_calls) == 2, "the tree is checked before and after the pre-flight"
    assert not any(command[0] == "cargo" for command in calls), (
        "staging and publication must not run after the second check fails"
    )


def test_guard_failure_stops_before_later_publish_work(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A dirty tree prevents pre-flight, workspace loading, and publication."""
    root = tmp_path / "workspace"
    root.mkdir()
    calls: list[tuple[str, ...]] = []

    def fail_later_work(*_args: object, **_kwargs: object) -> None:
        """Fail if any stage after the guard is reached."""
        message = "later publish work must not run after a guard failure"
        raise AssertionError(message)

    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", fail_later_work)
    monkeypatch.setattr(workspace_module, "load_workspace", fail_later_work)

    def dirty_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the guard probe and report a dirty tree."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        calls.append(tuple(command))
        return 0, " M Cargo.toml\0", ""

    with pytest.raises(publish.PublishPreflightError, match="uncommitted changes"):
        publish.run(
            root,
            make_config(),
            None,
            options=publish.PublishOptions(
                allow_dirty=False, command_runner=dirty_invoke
            ),
        )

    assert calls == [
        (
            "git",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=normal",
            "--ignore-submodules=none",
        )
    ], "nothing beyond the guard should run"
