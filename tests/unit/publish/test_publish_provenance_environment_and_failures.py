"""Tests for the adapter's environment binding, failure mapping, and sanitisation."""

import os
from pathlib import Path

import pytest

from lading.commands.publish_provenance_repository import (
    GitOperationalError,
    sanitize_detail,
)
from lading.runtime import CommandSpawnError

from .provenance_adapter_support import TAG, _adapter, _ScriptedRunner


def test_adapter_defaults_to_the_process_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without an injected environment the adapter reads ``os.environ``."""
    monkeypatch.setenv("LADING_PROVENANCE_PROBE", "present")
    command = ("git", "check-ref-format", f"refs/tags/{TAG}")
    runner = _ScriptedRunner({command: (0, "", "")})

    _adapter(runner, tmp_path).is_valid_tag_ref(TAG)

    env = runner.calls[0].env
    assert env is not None, "the adapter must bind the process environment"
    assert env["LADING_PROVENANCE_PROBE"] == "present", (
        "the process environment must reach the invocation"
    )
    assert env is not os.environ, "the adapter must pass a snapshot, not the mapping"


@pytest.mark.parametrize(
    "failure",
    [
        CommandSpawnError("git", FileNotFoundError("git missing")),
        ValueError("undecodable output"),
    ],
    ids=["spawn-failure", "runner-value-error"],
)
def test_runner_failures_become_operational_errors(
    tmp_path: Path, failure: BaseException
) -> None:
    """Both documented runner failures surface as one operational error."""
    runner = _ScriptedRunner(failure=failure)

    with pytest.raises(GitOperationalError, match="failed to validate"):
        _adapter(runner, tmp_path).is_valid_tag_ref(TAG)


def test_sanitize_detail_strips_url_userinfo() -> None:
    """A remote aliased to a credential-bearing URL never leaks the secret."""
    text = "fatal: unable to access 'https://user:secret@host/x.git/'"
    sanitized = sanitize_detail(text)

    assert "secret" not in sanitized, "userinfo must be stripped from the detail"
    assert "https://host/x.git" in sanitized, "the host must be retained"
    encoded = sanitize_detail("failed: https://user:pa@ss@host/x.git")
    assert "pa@ss" not in encoded, (
        "userinfo must be stripped up to the last '@' of the authority"
    )
    truncated = sanitize_detail("failed: https://user:secr")
    assert "secr" not in truncated, (
        "a credential cut off before its terminating '@' must still be stripped"
    )
    username_only = sanitize_detail("failed: https://release-token")
    assert "release-token" not in username_only, (
        "a username-only authority cut by the cap must still be stripped"
    )


def test_sanitize_detail_bounds_lines_and_characters() -> None:
    """Diagnostics are truncated from the tail, by lines and then characters."""
    many_lines = "\n".join(str(index) for index in range(30))

    assert sanitize_detail(many_lines, max_lines=2) == "0\n1", (
        "only the leading lines must be retained"
    )
    assert sanitize_detail("x" * 50, max_chars=10) == "x" * 10 + "...", (
        "a long line must be truncated with an ellipsis"
    )
