"""Shared runner double and helpers for the provenance adapter tests.

The Git-backed adapter is exercised through a scripted runner: each test
scripts the exact argv Git would receive, so a test states the evidence it is
answering and the adapter's parsing is what is under test. The assertions on
argv, environment, and capture controls live in the per-concern test modules.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

from lading.commands.publish_provenance_repository import (
    CargoReleaseProvenanceRepository,
)

if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls

TAG = "v1.0.0"
OID = "1" * 40
PEELED_OID = "2" * 40
LOW_SPEED_ARGUMENTS = (
    "-c",
    "http.lowSpeedLimit=1000",
    "-c",
    "http.lowSpeedTime=30",
)


@dc.dataclass(frozen=True, slots=True)
class _Call:
    """One command invocation observed by :class:`_ScriptedRunner`."""

    command: tuple[str, ...]
    cwd: Path | None
    env: cabc.Mapping[str, str] | None
    echo_stdout: bool
    controls: object | None


_SSH_CONFIG_COMMAND = ("git", "config", "--get", "core.sshCommand")


@dc.dataclass(slots=True)
class _ScriptedRunner:
    """Return responses keyed by exact argv while recording every invocation.

    The ``core.sshCommand`` probe answers "not configured" unless a test
    scripts it, so every remote-probe test does not have to restate it.
    """

    responses: dict[tuple[str, ...], tuple[int, str, str]] = dc.field(
        default_factory=dict
    )
    calls: list[_Call] = dc.field(default_factory=list)
    failure: BaseException | None = None

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the call, then return its scripted response."""
        echo_stdout = True if controls is None else controls.echo_stdout
        self.calls.append(_Call(tuple(command), cwd, env, echo_stdout, controls))
        if self.failure is not None:
            raise self.failure
        if tuple(command) == _SSH_CONFIG_COMMAND:
            return self.responses.get(_SSH_CONFIG_COMMAND, (1, "", ""))
        try:
            return self.responses[tuple(command)]
        except KeyError as exc:
            message = f"Unexpected command: {tuple(command)!r}"
            raise AssertionError(message) from exc


def _adapter(
    runner: _ScriptedRunner,
    root: Path,
    *,
    env: cabc.Mapping[str, str] | None = None,
) -> CargoReleaseProvenanceRepository:
    """Return an adapter bound to ``runner`` and ``root``."""
    return CargoReleaseProvenanceRepository(runner=runner, workspace_root=root, env=env)


def _adapter(
    runner: _ScriptedRunner,
    root: Path,
    *,
    env: cabc.Mapping[str, str] | None = None,
) -> CargoReleaseProvenanceRepository:
    """Return an adapter bound to ``runner`` and ``root``."""
    return CargoReleaseProvenanceRepository(runner=runner, workspace_root=root, env=env)


def _remote_command() -> tuple[str, ...]:
    """Return the exact argv the remote probe is expected to issue."""
    tag_ref = f"refs/tags/{TAG}"
    return (
        "git",
        *LOW_SPEED_ARGUMENTS,
        "ls-remote",
        "--exit-code",
        "--tags",
        "origin",
        tag_ref,
        f"{tag_ref}^{{}}",
    )


__all__ = [
    "LOW_SPEED_ARGUMENTS",
    "OID",
    "PEELED_OID",
    "TAG",
    "_SSH_CONFIG_COMMAND",
    "_ScriptedRunner",
    "_adapter",
    "_remote_command",
]
