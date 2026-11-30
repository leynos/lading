"""Shared helpers for exercising publish preflight behaviour in tests."""

import collections.abc as cabc
import typing as typ
from pathlib import Path

from lading.commands import (
    publish,
    publish_execution,
    publish_preflight,
)

from .conftest import _real_preflight, make_crate, make_workspace

if typ.TYPE_CHECKING:
    import pytest

    from lading import config as config_module
    from lading.runtime import CaptureControls
    from lading.workspace import WorkspaceGraph

CallRecord = tuple[tuple[str, ...], Path | None, cabc.Mapping[str, str] | None]
RecordedCommands = list[CallRecord]


def _setup_preflight_test(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    configuration: config_module.LadingConfig,
    crate_names: cabc.Sequence[str] | None = None,
) -> tuple[Path, WorkspaceGraph, RecordedCommands]:
    """Execute ``publish.run`` with optional crates and capture command calls."""
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", _real_preflight)
    root = tmp_path / "workspace"
    root.mkdir()
    selected_crates = ("alpha",) if crate_names is None else tuple(crate_names)
    workspace = make_workspace(
        root, *(make_crate(root, name) for name in selected_crates)
    )
    calls: RecordedCommands = []

    def recording_invoke(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the invocation and return a successful result."""
        calls.append((tuple(command), cwd, env))
        return 0, "", ""

    monkeypatch.setattr(publish_execution, "invoke", recording_invoke)
    publish.run(root, configuration, workspace)
    return root, workspace, calls


def _extract_cargo_test_call(
    calls: RecordedCommands,
) -> tuple[tuple[str, ...], Path | None]:
    """Return the captured cargo test command and working directory."""
    command, cwd, _env = next(
        entry
        for entry in calls
        if entry[0][0] == "cargo" and len(entry[0]) > 1 and entry[0][1] == "test"
    )
    return command, cwd
