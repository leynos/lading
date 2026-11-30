"""Tests for the adapter's local Git evidence: refs, tags, and commits."""

from pathlib import Path

import pytest

from lading.commands.publish_provenance_repository import (
    GitOperationalError,
)

from .provenance_adapter_support import (
    OID,
    TAG,
    _adapter,
    _ScriptedRunner,
)


def test_check_ref_format_argv_and_capture_settings(tmp_path: Path) -> None:
    """The ref probe runs in the workspace without mirroring stdout."""
    command = ("git", "check-ref-format", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (0, "", "")})

    valid = _adapter(runner, tmp_path, env={"MARKER": "1"}).is_valid_tag_ref(TAG)

    assert valid is True, "exit 0 must report a valid ref name"
    call = runner.calls[0]
    assert call.command == command, "the probe must ask Git to check the tag ref"
    assert call.cwd == tmp_path, "the probe must run in the workspace"
    assert call.echo_stdout is False, "a probe must not mirror its stdout"
    assert call.env is not None, "the adapter must bind an environment"
    assert call.env["MARKER"] == "1", "the injected environment must be passed"


def test_check_ref_format_reports_an_invalid_name(tmp_path: Path) -> None:
    """Exit 1 means Git rejected the name, which is an answer rather than a fault."""
    command = ("git", "check-ref-format", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (1, "", "")})

    valid = _adapter(runner, tmp_path).is_valid_tag_ref(TAG)

    assert valid is False, "exit 1 must report an invalid ref name"


def test_check_ref_format_translates_an_unexpected_status(tmp_path: Path) -> None:
    """Any other status is an operational failure carrying the bounded detail."""
    command = ("git", "check-ref-format", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (3, "", "fatal: boom\nsecond line")})

    with pytest.raises(GitOperationalError, match="exit code 3"):
        _adapter(runner, tmp_path).is_valid_tag_ref(TAG)


def test_find_local_tag_requires_an_exact_ref(tmp_path: Path) -> None:
    """A longer tag sharing the prefix is not the release tag."""
    command = ("git", "for-each-ref", "--format=%(refname)", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (0, f"refs/tags/{TAG}-next\n", "")})

    found = _adapter(runner, tmp_path).find_local_tag(TAG)

    assert found is None, "a prefix-sharing tag must not count as the release tag"


def test_find_local_tag_returns_the_full_ref(tmp_path: Path) -> None:
    """An exact match is returned as the full ref name."""
    command = ("git", "for-each-ref", "--format=%(refname)", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (0, f"refs/tags/{TAG}\n", "")})

    found = _adapter(runner, tmp_path).find_local_tag(TAG)

    assert found == f"refs/tags/{TAG}", "an exact match must yield the full ref name"


def test_find_local_tag_reports_a_git_failure(tmp_path: Path) -> None:
    """A failing ref listing is operational, not an absent tag."""
    command = ("git", "for-each-ref", "--format=%(refname)", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (128, "", "fatal: not a git repository")})

    with pytest.raises(GitOperationalError, match="not a git repository"):
        _adapter(runner, tmp_path).find_local_tag(TAG)


def test_resolve_commit_peels_the_revision(tmp_path: Path) -> None:
    """The commit probe asks Git to peel the revision to a commit."""
    command = ("git", "rev-parse", "--verify", "--quiet", f"refs/tags/{TAG}^{{commit}}")
    runner = _ScriptedRunner({command: (0, f"{OID}\n", "")})

    resolved = _adapter(runner, tmp_path).resolve_commit(f"refs/tags/{TAG}")

    assert resolved == OID, "the peeled commit OID must be returned"
    assert runner.calls[0].command == command, "the probe must ask Git to peel"


def test_resolve_commit_reports_a_non_commit_revision(tmp_path: Path) -> None:
    """Exit 1 is Git answering that the revision does not peel to a commit."""
    command = ("git", "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    runner = _ScriptedRunner({command: (1, "", "")})

    resolved = _adapter(runner, tmp_path).resolve_commit("HEAD")

    assert resolved is None, "an unresolvable revision must answer None"


def test_resolve_commit_keeps_an_operational_failure(tmp_path: Path) -> None:
    """A broken repository is a failure, not an unresolvable revision."""
    command = ("git", "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    runner = _ScriptedRunner({command: (128, "", "fatal: not a git repository")})

    with pytest.raises(GitOperationalError, match="not a git repository"):
        _adapter(runner, tmp_path).resolve_commit("HEAD")


def test_configured_remote_requires_an_exact_name(tmp_path: Path) -> None:
    """``git remote`` lists names; only an exact match counts as configured."""
    runner = _ScriptedRunner({("git", "remote"): (0, "origin\nupstream\n", "")})

    adapter = _adapter(runner, tmp_path)

    assert adapter.is_configured_remote("origin") is True, (
        "a listed remote must be accepted"
    )
    assert adapter.is_configured_remote("up") is False, (
        "a name that merely prefixes a listed remote must be rejected"
    )


def test_configured_remote_reports_a_git_failure(tmp_path: Path) -> None:
    """A failing remote listing is operational, not an absent remote."""
    runner = _ScriptedRunner({("git", "remote"): (128, "", "fatal: boom")})

    with pytest.raises(GitOperationalError, match="fatal: boom"):
        _adapter(runner, tmp_path).is_configured_remote("origin")


def test_local_tag_lookup_keeps_a_ref_containing_a_line_separator(
    tmp_path: Path,
) -> None:
    """The local listing is split on newlines only, so U+2028 stays in the ref."""
    tag = "release\u2028/1.2.3"
    command = ("git", "for-each-ref", "--format=%(refname)", f"refs/tags/{tag}")
    runner = _ScriptedRunner({command: (0, f"refs/tags/{tag}\n", "")})

    found = _adapter(runner, tmp_path).find_local_tag(tag)

    assert found == f"refs/tags/{tag}", "the exact ref must be found"
