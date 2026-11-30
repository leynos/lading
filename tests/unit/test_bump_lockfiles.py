"""Tests for Cargo lockfile regeneration after bump operations."""

import collections.abc as cabc
import dataclasses as dc
import operator
import pathlib
import shlex
import tempfile
import typing as typ
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lading.commands import bump_lockfiles
from lading.runtime import CaptureControls, CommandSpawnError
from tests.helpers.hypothesis_settings import filesystem_property_settings
from tests.helpers.path_normalization import normalized, normalized_invocations

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


@dc.dataclass(frozen=True, slots=True)
class _Invocation:
    """Recorded command invocation."""

    command: tuple[str, ...]
    cwd: Path | None


class _RecordingRunner:
    """Record command invocations and return a configured result."""

    def __init__(
        self,
        result: tuple[int, str, str] = (0, "", ""),
    ) -> None:
        """Record the result every invocation returns."""
        self.result = result
        self.invocations: list[_Invocation] = []

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record one command invocation."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del env, echo_stdout
        self.invocations.append(_Invocation(command=tuple(command), cwd=cwd))
        return self.result


def test_regenerate_lockfiles_includes_workspace_manifest(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """The workspace root manifest should always be regenerated."""
    runner = _RecordingRunner()

    lockfiles = bump_lockfiles.regenerate_lockfiles(
        tmp_path,
        (),
        runner=runner,
    )

    assert lockfiles == (tmp_path / "Cargo.lock",), (
        "with no configured manifests only the workspace root Cargo.lock is built"
    )
    assert normalized_invocations(runner.invocations, tmp_path) == snapshot, (
        "the root manifest invocation must match the recorded snapshot"
    )


def test_regenerate_lockfiles_uses_configured_manifests(tmp_path: Path) -> None:
    """Configured nested manifest paths should be passed to Cargo."""
    runner = _RecordingRunner()

    lockfiles = bump_lockfiles.regenerate_lockfiles(
        tmp_path,
        ("crates/nested/Cargo.toml",),
        runner=runner,
    )

    nested_manifest = tmp_path / "crates/nested/Cargo.toml"
    assert lockfiles == (
        tmp_path / "Cargo.lock",
        tmp_path / "crates/nested/Cargo.lock",
    ), "both the root and the configured nested manifest must produce lockfiles"
    assert runner.invocations[-1] == _Invocation(
        command=(
            "cargo",
            "update",
            "--workspace",
            "--manifest-path",
            str(nested_manifest),
        ),
        cwd=tmp_path,
    ), "the nested manifest must be regenerated with cargo update in the workspace root"


def test_regenerate_lockfiles_deduplicates_root_manifest(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """Explicit root manifest entries should not trigger duplicate rebuilds."""
    runner = _RecordingRunner()

    lockfiles = bump_lockfiles.regenerate_lockfiles(
        tmp_path,
        ("Cargo.toml", "./Cargo.toml", "crates/nested/Cargo.toml"),
        runner=runner,
    )

    assert lockfiles == (
        tmp_path / "Cargo.lock",
        tmp_path / "crates/nested/Cargo.lock",
    ), "explicit root manifest entries must not produce a duplicate Cargo.lock"
    commands = [invocation.command for invocation in runner.invocations]
    # Scrub the nested crate root first; otherwise it collapses into the
    # broader tmp prefix and the snapshot cannot show the two distinct roots.
    # These are plain string tuples rather than recorded objects, so the
    # rendering is already free of any native ``Path`` class name.
    nested_root = tmp_path / "crates" / "nested"
    scrubbed = normalized(repr(commands), nested_root, placeholder="<nested-crate>")
    assert normalized(scrubbed, tmp_path) == snapshot, (
        "the deduplicated invocation list must match the recorded snapshot"
    )


@pytest.mark.parametrize(
    ("manifest", "expected_message"),
    [
        ("../outside/Cargo.toml", "within the workspace"),
        ("Cargo.lock", "Cargo.toml file"),
        ("crates/nested/foo.toml", "Cargo.toml file"),
    ],
)
def test_regenerate_lockfiles_rejects_invalid_targets_without_running_cargo(
    tmp_path: Path,
    manifest: str,
    expected_message: str,
) -> None:
    """Invalid configured manifests should fail before invoking Cargo."""
    runner = _RecordingRunner()

    with pytest.raises(
        bump_lockfiles.LockfileRegenerationError, match=expected_message
    ):
        bump_lockfiles.regenerate_lockfiles(
            tmp_path,
            (manifest,),
            runner=runner,
        )

    assert not runner.invocations, (
        "an invalid configured manifest must be rejected before Cargo runs"
    )


def test_regenerate_lockfiles_surfaces_cargo_failure(tmp_path: Path) -> None:
    """A failing cargo invocation should abort the bump."""
    runner = _RecordingRunner(result=(101, "", "failed to resolve"))

    with pytest.raises(
        bump_lockfiles.LockfileRegenerationError, match="failed to resolve"
    ):
        bump_lockfiles.regenerate_lockfiles(
            tmp_path,
            (),
            runner=runner,
        )


def test_regenerate_lockfiles_partial_failure_updates_earlier_lockfiles(
    tmp_path: pathlib.Path,
) -> None:
    """First lockfile update commits to disk even when a later one fails.

    This documents the partial-update semantics: regeneration is not atomic.
    """
    nested = tmp_path / "crates" / "sub"
    nested.mkdir(parents=True)
    (nested / "Cargo.toml").write_text('[package]\nname = "sub"\nversion = "0.1.0"\n')
    invocations: list[str] = []

    def partial_runner(
        command: cabc.Sequence[str],
        *,
        cwd: pathlib.Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail only the nested manifest and record every manifest invoked."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        manifest = next((a for a in command if a.endswith("Cargo.toml")), None)
        invocations.append(str(manifest))
        # Fail only on the nested manifest invocation.
        if manifest and "crates" in manifest:
            return (1, "", "simulated cargo failure")
        return (0, "", "")

    with pytest.raises(
        bump_lockfiles.LockfileRegenerationError,
        match="simulated cargo failure",
    ):
        bump_lockfiles.regenerate_lockfiles(
            tmp_path,
            ["crates/sub/Cargo.toml"],
            runner=partial_runner,
        )

    # Root manifest was successfully processed before the failure.
    assert len(invocations) == 2, (
        "the failing nested manifest must not stop the earlier root manifest "
        "from being processed"
    )
    assert any("crates" not in inv for inv in invocations), (
        "root manifest must have been invoked first"
    )


def test_regenerate_lockfiles_wraps_command_spawn_errors(tmp_path: Path) -> None:
    """Command spawn failures should retain context and their cause."""
    spawn_error = CommandSpawnError("cargo", FileNotFoundError("cargo"))

    def failing_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Raise the boom spawn error so the aggregate records its cause."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        raise spawn_error

    with pytest.raises(bump_lockfiles.LockfileRegenerationError) as exc_info:
        bump_lockfiles.regenerate_lockfiles(
            tmp_path,
            (),
            runner=failing_runner,
        )

    root_manifest = (tmp_path / "Cargo.toml").resolve()
    expected_message = (
        f"Cargo lockfile regeneration failed for {root_manifest}: {spawn_error}"
    )
    assert str(exc_info.value) == expected_message, (
        "wrapped spawn failure must retain the contextual exception message"
    )
    assert exc_info.value.__cause__ is spawn_error, (
        "wrapped spawn failure must retain CommandSpawnError as __cause__"
    )


def test_regenerate_lockfiles_propagates_unexpected_runner_defects(
    tmp_path: Path,
) -> None:
    """Unexpected injected-runner defects should escape unchanged."""
    defect = RuntimeError("runner invariant violated")

    def defective_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Raise the injected defect to check that it escapes unchanged."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        raise defect

    with pytest.raises(RuntimeError) as exc_info:
        bump_lockfiles.regenerate_lockfiles(tmp_path, (), runner=defective_runner)

    assert exc_info.value is defect, (
        "unexpected runner defect must propagate as the original exception"
    )


# ---------------------------------------------------------------------------
# Hypothesis property tests for manifest-path resolution (issue #93)
# ---------------------------------------------------------------------------


def _selective_failure_runner(
    failing_manifests: set[Path],
) -> tuple[cabc.Callable[..., tuple[int, str, str]], list[Path]]:
    """Return a runner failing for ``failing_manifests`` and its call log."""
    attempted: list[Path] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Return failure for manifests in the failing set and log every attempt."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del cwd, env, echo_stdout
        manifest = Path(command[-1])
        attempted.append(manifest)
        if manifest in failing_manifests:
            return 101, "", "error: dependency conflict"
        return 0, "", ""

    return runner, attempted


def _prepare_manifest_fixture(
    root: Path,
    *,
    fail_root: bool,
    crates: list[tuple[str, bool]],
) -> tuple[list[Path], set[Path]]:
    """Create manifest files under root and record which should fail."""
    (root / "Cargo.toml").write_text("", encoding="utf-8")
    expected_order = [(root / "Cargo.toml").resolve()]
    failing: set[Path] = set()
    if fail_root:
        failing.add(expected_order[0])
    for name, should_fail in crates:
        (root / name).mkdir()
        (root / name / "Cargo.toml").write_text("", encoding="utf-8")
        manifest = (root / name / "Cargo.toml").resolve()
        expected_order.append(manifest)
        if should_fail:
            failing.add(manifest)
    return expected_order, failing


def _assert_failure_message_reports_each_once(message: str, failing: set[Path]) -> None:
    """Assert every failing manifest has exactly one repair line."""
    repair_lines = message.count("cargo update --workspace --manifest-path")
    assert repair_lines == len(failing), (
        f"expected one repair line per failure; got {repair_lines} for "
        f"{len(failing)} failure(s): {message}"
    )
    for manifest in failing:
        assert shlex.quote(str(manifest)) in message, (
            f"failed manifest {manifest} should appear in: {message}"
        )


@pytest.fixture
def ab_workspace(tmp_path: Path) -> Path:
    """Create a workspace with root and ``a``/``b`` member ``Cargo.toml`` files.

    Parameters
    ----------
    tmp_path : Path
        Pytest temporary directory used as the workspace root.

    Returns
    -------
    Path
        The workspace root directory.

    Examples
    --------
    >>> def test_manifests_exist(ab_workspace):  # doctest: +SKIP
    ...     sorted(p.name for p in ab_workspace.iterdir())
    ['Cargo.toml', 'a', 'b']
    """
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "Cargo.toml").write_text("", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")
    return tmp_path


def test_regenerate_lockfiles_attempts_all_manifests_after_failure(
    ab_workspace: Path,
) -> None:
    """A mid-list cargo failure does not skip the remaining manifests."""
    failing = (ab_workspace / "a" / "Cargo.toml").resolve()
    runner, attempted = _selective_failure_runner({failing})

    with pytest.raises(bump_lockfiles.LockfileRegenerationError) as excinfo:
        bump_lockfiles.regenerate_lockfiles(
            ab_workspace,
            ("a/Cargo.toml", "b/Cargo.toml"),
            runner=runner,
        )

    expected_order = [
        (ab_workspace / "Cargo.toml").resolve(),
        failing,
        (ab_workspace / "b" / "Cargo.toml").resolve(),
    ]
    assert attempted == expected_order, (
        f"every manifest should be attempted in order; "
        f"expected {expected_order}, got {attempted}"
    )
    message = str(excinfo.value)
    assert "failed for 1 manifest(s)" in message, (
        f"aggregate header should count one failure; got: {message}"
    )
    assert str(failing) in message, (
        f"the failed manifest should be named in the message; got: {message}"
    )
    assert f"cargo update --workspace --manifest-path {failing}" in message, (
        f"the repair command for the failed manifest should be present; got: {message}"
    )
    assert str((ab_workspace / "b" / "Cargo.toml").resolve()) not in message, (
        f"the successful manifest should not appear in the repair list; got: {message}"
    )


def test_regenerate_lockfiles_aggregates_multiple_failures(
    ab_workspace: Path, snapshot: SnapshotAssertion
) -> None:
    """Every failed manifest is listed once with its repair command."""
    failing = {
        (ab_workspace / "a" / "Cargo.toml").resolve(),
        (ab_workspace / "b" / "Cargo.toml").resolve(),
    }
    runner, _ = _selective_failure_runner(failing)

    with pytest.raises(bump_lockfiles.LockfileRegenerationError) as excinfo:
        bump_lockfiles.regenerate_lockfiles(
            ab_workspace,
            ("a/Cargo.toml", "b/Cargo.toml"),
            runner=runner,
        )

    message = str(excinfo.value)
    assert "failed for 2 manifest(s)" in message, (
        f"aggregate header should count two failures; got: {message}"
    )
    for manifest in failing:
        assert message.count(f"--manifest-path {manifest}") == 1, (
            f"each failed manifest should be listed exactly once; got: {message}"
        )
    assert snapshot == message.replace(str(ab_workspace), "<workspace>"), (
        "the aggregated failure message must match the recorded snapshot"
    )


def test_regenerate_lockfiles_aggregate_chains_first_underlying_cause(
    ab_workspace: Path,
) -> None:
    """The aggregated error chains from the first failure's underlying cause."""
    boom = CommandSpawnError("cargo", FileNotFoundError("cargo"))

    def failing_runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Raise the boom spawn error so the aggregate records its cause."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        raise boom

    with pytest.raises(bump_lockfiles.LockfileRegenerationError) as excinfo:
        bump_lockfiles.regenerate_lockfiles(
            ab_workspace,
            ("a/Cargo.toml", "b/Cargo.toml"),
            runner=failing_runner,
        )

    assert "failed for 3 manifest(s)" in str(excinfo.value), (
        f"all three manifests should fail and aggregate; got: {excinfo.value}"
    )
    assert excinfo.value.__cause__ is boom, (
        "aggregated error should chain from the first failure's underlying "
        f"cause, not the wrapper; got __cause__={excinfo.value.__cause__!r}"
    )


def test_regenerate_lockfiles_single_manifest_reraises_unchanged(
    tmp_path: Path,
) -> None:
    """A lone workspace-root failure re-raises the plain error, not the aggregate."""
    runner = _RecordingRunner(result=(101, "", "boom detail"))

    with pytest.raises(bump_lockfiles.LockfileRegenerationError) as excinfo:
        bump_lockfiles.regenerate_lockfiles(tmp_path, (), runner=runner)

    message = str(excinfo.value)
    root_manifest = (tmp_path / "Cargo.toml").resolve()
    assert str(root_manifest) in message, message
    assert "boom detail" in message, message
    # No aggregate wrapper: no "N manifest(s)" header and no repair list.
    assert "manifest(s)" not in message, message
    assert "Manifests already carry the new version" not in message, message
    assert "cargo update --workspace --manifest-path" not in message, message


@given(
    spec=st.tuples(
        st.booleans(),
        st.lists(
            st.tuples(
                st.text(alphabet="abcdefghij", min_size=1, max_size=4),
                st.booleans(),
            ),
            min_size=1,
            max_size=5,
            unique_by=operator.itemgetter(0),
        ),
    ),
)
@filesystem_property_settings(max_examples=50)
def test_regenerate_lockfiles_attempts_all_and_reports_each_failure_once(
    spec: tuple[bool, list[tuple[str, bool]]],
) -> None:
    """Every manifest is attempted and each failure is reported exactly once."""
    fail_root, crates = spec
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        expected_order, failing = _prepare_manifest_fixture(
            root, fail_root=fail_root, crates=crates
        )
        runner, attempted = _selective_failure_runner(failing)
        configured = tuple(f"{name}/Cargo.toml" for name, _ in crates)

        if failing:
            with pytest.raises(bump_lockfiles.LockfileRegenerationError) as excinfo:
                bump_lockfiles.regenerate_lockfiles(root, configured, runner=runner)
            _assert_failure_message_reports_each_once(str(excinfo.value), failing)
        else:
            regenerated = bump_lockfiles.regenerate_lockfiles(
                root, configured, runner=runner
            )
            assert len(regenerated) == len(expected_order), (
                "all lockfiles should be regenerated when nothing fails"
            )

        assert attempted == expected_order, (
            f"every manifest should be attempted once, in order; "
            f"expected {expected_order}, got {attempted}"
        )
