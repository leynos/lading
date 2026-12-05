"""Snapshot tests for lockfile-related CLI output (issue #81).

PR #75 introduced two text outputs that were previously verified only by
substring matching: the ``(lockfile)`` suffix in ``lading bump`` result
messages and the multi-line stale-lockfile error raised by
``lading publish``. These snapshots exercise the public command entry points
and lock in the exact formats.
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path

import pytest

from lading import config
from lading.commands import bump, lockfile, lockfile_repository, publish
from lading.workspace import WorkspaceGraph

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from lading.runtime import CaptureControls


class TestBumpLockfileMessages:
    """Snapshot bump messages for root and nested lockfiles."""

    @pytest.mark.parametrize(
        "lockfile_paths",
        [
            pytest.param(
                (Path("Cargo.lock"),),
                id="root",
            ),
            pytest.param(
                (
                    Path("Cargo.lock"),
                    Path("tests/ui_lints/Cargo.lock"),
                ),
                id="nested",
            ),
        ],
    )
    def test_message(
        self,
        monkeypatch: pytest.MonkeyPatch,
        snapshot: SnapshotAssertion,
        tmp_path: Path,
        lockfile_paths: tuple[Path, ...],
    ) -> None:
        """The public bump command renders lockfiles relative to the workspace."""
        target_version = "1.2.3"
        (tmp_path / "Cargo.toml").write_text(
            '[workspace]\nmembers = []\n\n[workspace.package]\nversion = "0.1.0"\n',
            encoding="utf-8",
        )
        workspace = WorkspaceGraph(workspace_root=tmp_path, crates=())

        def fake_plan(
            _repository: object,
            workspace_root: Path,
            _lockfile_manifests: tuple[str, ...],
        ) -> object:
            """Return a plan naming the parametrised lockfiles."""
            from lading.commands.bump_lockfile_planning import LockfilePlan

            return LockfilePlan(
                root=workspace_root,
                manifests=(workspace_root / "Cargo.toml",),
                lockfiles=tuple(workspace_root / path for path in lockfile_paths),
            )

        monkeypatch.setattr(
            bump.bump_lockfiles.CargoLockfileRepository,
            "plan_lockfiles",
            fake_plan,
        )
        monkeypatch.setattr(
            bump.bump_lockfiles.CargoLockfileRepository,
            "regenerate_planned",
            lambda _repository, plan: plan.lockfiles,
        )

        message = bump.run(
            tmp_path,
            target_version,
            options=bump.BumpOptions(
                rebuild_lockfiles=True,
                configuration=config.LadingConfig(),
                workspace=workspace,
            ),
        )

        assert f"Updated version to {target_version}" in message, (
            "the bump summary must report the version that was applied"
        )
        assert "1 manifest(s)" in message, (
            "the bump summary must count the manifests it rewrote"
        )
        assert f"{len(lockfile_paths)} lockfile(s)" in message, (
            "the bump summary must count the lockfiles it regenerated"
        )
        for lockfile_path in lockfile_paths:
            assert f"- {lockfile_path} (lockfile)" in message, (
                "each regenerated lockfile must be listed with its "
                "workspace-relative path and the (lockfile) suffix"
            )
        assert snapshot == message, (
            "the bump lockfile summary must match the recorded snapshot"
        )


@pytest.mark.usefixtures("enable_publish_preflight")
class TestStaleLockfileMessages:
    """Snapshot stale-lockfile errors for one and multiple lockfiles."""

    @pytest.mark.parametrize(
        "lockfile_paths",
        [
            pytest.param(
                (Path("Cargo.lock"),),
                id="single",
            ),
            pytest.param(
                (
                    Path("Cargo.lock"),
                    Path("nested/Cargo.lock"),
                ),
                id="multiple",
            ),
        ],
    )
    def test_message(
        self,
        monkeypatch: pytest.MonkeyPatch,
        snapshot: SnapshotAssertion,
        tmp_path: Path,
        lockfile_paths: tuple[Path, ...],
    ) -> None:
        """The public publish command reports every stale lockfile repair."""
        lockfiles = tuple(tmp_path / path for path in lockfile_paths)
        monkeypatch.setattr(
            lockfile_repository.CargoLockfileInspectionRepository,
            "discover_tracked_lockfiles",
            lambda _repository, _root: tuple(lockfiles),
        )
        monkeypatch.setattr(
            lockfile_repository.CargoLockfileInspectionRepository,
            "validate_lockfile_freshness",
            lambda _repository, _manifest: lockfile.LockfileFreshness(
                is_fresh=False,
                is_stale=True,
                detail="the lock file needs to be updated",
            ),
        )

        def runner(
            command: cabc.Sequence[str],
            *,
            cwd: Path | None = None,
            env: cabc.Mapping[str, str] | None = None,
            controls: CaptureControls | None = None,
        ) -> tuple[int, str, str]:
            """Return a successful no-output command result."""
            echo_stdout = True if controls is None else controls.echo_stdout
            del command, cwd, env, echo_stdout
            return 0, "", ""

        workspace = WorkspaceGraph(workspace_root=tmp_path, crates=())
        with pytest.raises(publish.PublishPreflightError) as excinfo:
            publish.run(
                tmp_path,
                config.LadingConfig(),
                workspace,
                options=publish.PublishOptions(command_runner=runner),
            )

        message = str(excinfo.value)
        for lockfile_path in lockfiles:
            assert f"- {lockfile_path}" in message, (
                "the stale-lockfile diagnostic must name every offending lockfile path"
            )
            assert (
                f"cargo generate-lockfile --manifest-path "
                f"{lockfile_path.parent / 'Cargo.toml'}"
            ) in message, (
                "the stale-lockfile diagnostic must offer the exact "
                "regeneration command for each offending manifest"
            )
        message = message.replace("\\", "/")
        for position, lockfile_path in enumerate(lockfiles, start=1):
            staged_manifest = lockfile_path.parent / "Cargo.toml"
            message = message.replace(
                str(lockfile_path).replace("\\", "/"), f"<lockfile {position}>"
            )
            message = message.replace(
                str(staged_manifest).replace("\\", "/"), f"<manifest {position}>"
            )
        assert snapshot == message, "stale lockfile message should use stable paths"
