"""Unit tests for the publish working-tree status guard."""

import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_worktree
from lading.commands.publish_errors import PublishPreflightError

from .worktree_guard_helpers import (
    _STATUS_COMMAND,
    CallRecord,
    _dispatch_runner,
)

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


def test_parse_dirty_paths_reads_nul_delimited_records() -> None:
    """Each NUL-delimited record yields its status columns and path."""
    entries = publish_worktree._parse_dirty_paths(" M Cargo.toml\0?? notes.txt\0")

    assert [(entry.status, entry.path) for entry in entries] == [
        (" M", "Cargo.toml"),
        ("??", "notes.txt"),
    ], entries


def test_parse_dirty_paths_attaches_rename_and_copy_sources() -> None:
    """Rename and copy records consume the following record as their source."""
    entries = publish_worktree._parse_dirty_paths(
        "R  crates/new.rs\0crates/old.rs\0C  beta.rs\0alpha.rs\0"
    )

    assert [(entry.status, entry.source, entry.path) for entry in entries] == [
        ("R ", "crates/old.rs", "crates/new.rs"),
        ("C ", "alpha.rs", "beta.rs"),
    ], entries


def test_parse_dirty_paths_preserves_paths_with_spaces() -> None:
    """A NUL-delimited path may contain spaces without ambiguity."""
    entries = publish_worktree._parse_dirty_paths(
        "?? notes and plans.txt\0 M crate dir/Cargo.toml\0"
    )

    assert [entry.path for entry in entries] == [
        "notes and plans.txt",
        "crate dir/Cargo.toml",
    ], entries


def test_dirty_report_limits_entries_and_counts_the_remainder() -> None:
    """At most twenty entries are listed, followed by the remainder count."""
    stdout = "".join(f" M file{index}.txt\0" for index in range(25))
    entries = publish_worktree._parse_dirty_paths(stdout)

    message = publish_worktree._dirty_worktree_message(entries)

    listed = [line for line in message.splitlines() if line.startswith("- ")]
    assert len(listed) == 21, "twenty entries plus the remainder line"
    assert listed[-1] == "- ... and 5 more", listed[-1]
    assert "relative to the repository root" in message, message


def test_clean_tree_returns_without_logging(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A clean snapshot raises nothing and logs nothing."""
    calls: list[CallRecord] = []

    with caplog.at_level(logging.WARNING, logger=publish_worktree.LOGGER.name):
        publish_worktree._verify_clean_working_tree(
            tmp_path, runner=_dispatch_runner({}, calls=calls)
        )

    assert calls, "the guard must still probe git"
    assert caplog.records == [], caplog.records


def test_guard_requests_quiet_git_output(tmp_path: Path) -> None:
    """The status snapshot is parsed, never mirrored to the console."""
    calls: list[CallRecord] = []

    publish_worktree._verify_clean_working_tree(
        tmp_path, runner=_dispatch_runner({}, calls=calls)
    )

    command, cwd, _env, echo_stdout = calls[0]
    assert command == _STATUS_COMMAND, command
    assert cwd == tmp_path, "the probe must run in the workspace root"
    assert echo_stdout is False, "porcelain output must not reach stdout"


def test_guard_forwards_the_environment(tmp_path: Path) -> None:
    """The configured pre-flight environment reaches the git invocation."""
    calls: list[CallRecord] = []
    environment = {"DYLINT_LOCALE": "cy"}

    publish_worktree._verify_clean_working_tree(
        tmp_path,
        runner=_dispatch_runner({}, calls=calls),
        env=environment,
    )

    assert calls[0][2] == environment, calls[0]


def test_guard_scrubs_git_repository_selectors(tmp_path: Path) -> None:
    """Inherited selectors cannot redirect the guard to another repository."""
    calls: list[CallRecord] = []
    environment = {
        "KEEP": "value",
        "GIT_DIR": "/elsewhere/.git",
        "GIT_WORK_TREE": "/elsewhere",
        "GIT_INDEX_FILE": "/elsewhere/index",
        "GIT_OBJECT_DIRECTORY": "/elsewhere/objects",
        "GIT_COMMON_DIR": "/elsewhere/common",
    }

    publish_worktree._verify_clean_working_tree(
        tmp_path,
        runner=_dispatch_runner({}, calls=calls),
        env=environment,
    )

    assert calls[0][2] == {"KEEP": "value"}, calls[0]


def test_guard_scrubs_inherited_selectors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A selector in the process environment is removed without an overlay."""
    monkeypatch.setenv("GIT_DIR", "/elsewhere/.git")
    calls: list[CallRecord] = []

    publish_worktree._verify_clean_working_tree(
        tmp_path, runner=_dispatch_runner({}, calls=calls)
    )

    environment = calls[0][2]
    assert environment is not None, "the guard must pass an explicit environment"
    assert "GIT_DIR" not in environment, environment


def test_unrepresentable_paths_fail_closed(
    snapshot: SnapshotAssertion, tmp_path: Path
) -> None:
    """A replacement character is not listed lossily or guessed at."""
    calls: list[CallRecord] = []
    runner = _dispatch_runner(
        {_STATUS_COMMAND: (0, "R  new �.txt\0old �.txt\0", "")},
        calls=calls,
    )

    with pytest.raises(PublishPreflightError) as excinfo:
        publish_worktree._verify_clean_working_tree(tmp_path, runner=runner)

    assert str(excinfo.value) == snapshot(), (
        "the fail-closed non-UTF-8 message must not drift"
    )
    assert len(calls) == 1, "no second status snapshot may be taken"
    assert calls[0][0] == _STATUS_COMMAND, calls[0]


def test_verify_clean_working_tree_detects_dirty_state(
    snapshot: SnapshotAssertion, tmp_path: Path
) -> None:
    """A dirty tree reports its paths relative to the repository root."""
    runner = _dispatch_runner({
        _STATUS_COMMAND: (0, " M Cargo.toml\0?? notes and plans.txt\0", "")
    })

    with pytest.raises(PublishPreflightError) as excinfo:
        publish_worktree._verify_clean_working_tree(tmp_path, runner=runner)

    assert str(excinfo.value) == snapshot(), (
        "the operator-facing dirty-tree message must not drift"
    )


def test_verify_clean_working_tree_reports_missing_repo(
    snapshot: SnapshotAssertion, tmp_path: Path
) -> None:
    """A missing git repository surfaces a descriptive error."""
    runner = _dispatch_runner({
        _STATUS_COMMAND: (128, "", "fatal: Not a git repository")
    })

    with pytest.raises(PublishPreflightError) as excinfo:
        publish_worktree._verify_clean_working_tree(tmp_path, runner=runner)

    message = str(excinfo.value)
    assert "git repository" in message, message
    assert "fatal" in message, "git's own diagnostic must be preserved"
    assert message == snapshot(), (
        "the operator-facing missing-repository message must not drift"
    )


def test_guard_reports_other_git_failures(tmp_path: Path) -> None:
    """A generic non-zero exit is reported with git's detail."""
    runner = _dispatch_runner({_STATUS_COMMAND: (1, "", "boom")})

    with pytest.raises(PublishPreflightError) as excinfo:
        publish_worktree._verify_clean_working_tree(tmp_path, runner=runner)

    message = str(excinfo.value)
    assert "Failed to verify workspace state with git status" in message, message
    assert "boom" in message, "git's stderr must be preserved"
