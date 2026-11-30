"""Tests for the adapter's remote tag probe."""

from pathlib import Path

import pytest

from lading.commands.publish_provenance_repository import (
    GitOperationalError,
)
from lading.runtime import CaptureControls

from .provenance_adapter_support import (
    _SSH_CONFIG_COMMAND,
    LOW_SPEED_ARGUMENTS,
    OID,
    PEELED_OID,
    TAG,
    _adapter,
    _remote_command,
    _ScriptedRunner,
)


def test_remote_probe_prefers_the_peeled_oid(tmp_path: Path) -> None:
    """An annotated tag lists both refs; the peeled commit OID wins."""
    output = f"{OID}\trefs/tags/{TAG}\n{PEELED_OID}\trefs/tags/{TAG}^{{}}\n"
    runner = _ScriptedRunner({_remote_command(): (0, output, "")})

    resolved = _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)

    assert resolved == PEELED_OID, "the peeled OID names the tagged commit"


def test_remote_probe_accepts_a_lightweight_tag(tmp_path: Path) -> None:
    """A lightweight tag lists only the tag ref, which names the commit."""
    runner = _ScriptedRunner({_remote_command(): (0, f"{OID}\trefs/tags/{TAG}\n", "")})

    resolved = _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)

    assert resolved == OID, "a lightweight tag's own OID names the commit"


def test_remote_probe_ignores_inexact_refs(tmp_path: Path) -> None:
    """A tail match on a longer tag name is not the release tag."""
    output = f"{OID}\trefs/tags/{TAG}-next\n"
    runner = _ScriptedRunner({_remote_command(): (0, output, "")})

    resolved = _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)

    assert resolved is None, "an inexact ref must not satisfy the probe"


def test_remote_probe_reports_a_missing_tag(tmp_path: Path) -> None:
    """Exit 2 is ``--exit-code`` reporting that the remote matched nothing."""
    runner = _ScriptedRunner({_remote_command(): (2, "", "")})

    resolved = _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)

    assert resolved is None, "exit 2 means the remote does not have the tag"


def test_remote_probe_reports_an_operational_failure(tmp_path: Path) -> None:
    """Any other status means the probe itself failed."""
    runner = _ScriptedRunner({
        _remote_command(): (128, "", "ssh: Could not resolve hostname example")
    })

    with pytest.raises(GitOperationalError, match="Could not resolve hostname"):
        _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)


def test_remote_probe_is_non_interactive_and_time_bounded(tmp_path: Path) -> None:
    """The network probe disables prompting and bounds a stalled transfer."""
    runner = _ScriptedRunner({_remote_command(): (2, "", "")})

    _adapter(runner, tmp_path, env={"PATH": "/usr/bin"}).remote_tag_oid("origin", TAG)

    call = next(call for call in runner.calls if "ls-remote" in call.command)
    expected_prefix = ("git", *LOW_SPEED_ARGUMENTS)
    assert call.command[: len(expected_prefix)] == expected_prefix, (
        "the remote probe must bound a stalled transfer with -c settings"
    )
    assert call.echo_stdout is False, "the probe must not mirror its stdout"
    controls = call.controls
    assert isinstance(controls, CaptureControls), "the probe must pass capture controls"
    assert controls.echo_stderr is False, "unsanitized stderr must not be relayed"
    assert controls.timeout is not None, (
        "the probe must carry a whole-invocation deadline"
    )
    assert call.env is not None, "the probe must bind an environment"
    assert call.env["GIT_TERMINAL_PROMPT"] == "0", "the probe must not prompt"
    assert call.env["GIT_SSH_COMMAND"] == "ssh -o BatchMode=yes", (
        "an unconfigured SSH transport must not prompt"
    )
    assert call.env["PATH"] == "/usr/bin", "the injected environment must be passed"


def test_remote_probe_keeps_an_operator_ssh_command(tmp_path: Path) -> None:
    """A ``GIT_SSH_COMMAND`` in the environment is not replaced."""
    runner = _ScriptedRunner({_remote_command(): (2, "", "")})

    _adapter(
        runner, tmp_path, env={"GIT_SSH_COMMAND": "/usr/bin/ssh -F config"}
    ).remote_tag_oid("origin", TAG)

    call = next(call for call in runner.calls if "ls-remote" in call.command)
    env = call.env
    assert env is not None, "the probe must bind an environment"
    assert env["GIT_SSH_COMMAND"] == "/usr/bin/ssh -F config", (
        "a caller-supplied SSH command must not be replaced"
    )


def test_remote_probe_keeps_a_configured_core_ssh_command(tmp_path: Path) -> None:
    """A repository's ``core.sshCommand`` is not overridden by a default."""
    runner = _ScriptedRunner({
        _SSH_CONFIG_COMMAND: (0, "/usr/bin/ssh -i /keys/release\n", ""),
        _remote_command(): (2, "", ""),
    })

    _adapter(runner, tmp_path, env={"PATH": "/usr/bin"}).remote_tag_oid("origin", TAG)

    probe = next(call for call in runner.calls if "ls-remote" in call.command)
    env = probe.env
    assert env is not None, "the probe must bind an environment"
    assert "GIT_SSH_COMMAND" not in env, (
        "the default must not override the operator's core.sshCommand"
    )


def test_remote_probe_reports_a_failed_ssh_config_read(tmp_path: Path) -> None:
    """A broken configuration is an operational failure, not "not configured"."""
    runner = _ScriptedRunner({
        _SSH_CONFIG_COMMAND: (128, "", "fatal: bad config file"),
    })

    with pytest.raises(GitOperationalError, match="bad config file"):
        _adapter(runner, tmp_path).remote_tag_oid("origin", TAG)


def test_remote_probe_keeps_a_ref_containing_a_line_separator(
    tmp_path: Path,
) -> None:
    """A ref containing U+2028 is one record, not two."""
    tag = "release\u2028/1.2.3"
    tag_ref = f"refs/tags/{tag}"
    command = (
        "git",
        *LOW_SPEED_ARGUMENTS,
        "ls-remote",
        "--exit-code",
        "--tags",
        "origin",
        tag_ref,
        f"{tag_ref}^{{}}",
    )
    runner = _ScriptedRunner({command: (0, f"{OID}\t{tag_ref}\n", "")})

    resolved = _adapter(runner, tmp_path).remote_tag_oid("origin", tag)

    assert resolved == OID, "the ref must not be split at the line separator"
