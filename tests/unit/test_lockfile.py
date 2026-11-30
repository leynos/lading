"""Unit tests for Cargo lockfile helper functions."""

import collections.abc as cabc
import logging
import string
import tempfile
import typing as typ
from pathlib import Path

import hypothesis.strategies as st
import pytest
from hypothesis import given

from lading.commands import lockfile
from lading.utils import metrics
from tests.helpers.hypothesis_settings import filesystem_property_settings

if typ.TYPE_CHECKING:
    from _pytest.logging import LogCaptureFixture

    from lading.runtime import CaptureControls

# ---------------------------------------------------------------------------
# Hypothesis strategies for _lockfiles_with_manifests property tests
# ---------------------------------------------------------------------------

_safe_component: st.SearchStrategy[str] = st.text(
    alphabet=string.ascii_lowercase + string.digits + "_-",
    min_size=1,
    max_size=16,
).filter(lambda s: s != "target")

_path_component: st.SearchStrategy[str] = st.one_of(st.just("target"), _safe_component)

_lockfile_line: st.SearchStrategy[str] = st.lists(
    _path_component, min_size=1, max_size=4
).map(lambda parts: "/".join(parts) + "/Cargo.lock")

_hypothesis_stdout: st.SearchStrategy[str] = st.lists(
    st.one_of(_lockfile_line, st.just(""), st.just("   ")),
    min_size=0,
    max_size=20,
).map("\n".join)

_HYPOTHESIS_WORKSPACE = Path("/repo")


@pytest.mark.usefixtures("_metrics_registry")
def test_discover_tracked_lockfiles_returns_empty_result(tmp_path: Path) -> None:
    """Empty git output produces no lockfiles and records no discovery metric."""
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        assert command == ("git", "ls-files", "**/Cargo.lock", "Cargo.lock"), (
            "discovery must invoke git ls-files on the expected pathspec"
        )
        assert cwd == tmp_path, "git ls-files must run in the workspace root"
        return 0, "", ""

    result = lockfile.discover_tracked_lockfiles(tmp_path, runner)
    assert not result, (
        "git repo with no tracked lockfiles should return an empty tuple; "
        f"got {result!r}"
    )
    # A zero-count discovery must not record a counter, so quiet runs stay quiet.
    assert metrics.counter_value(lockfile.DISCOVERED_LOCKFILES_METRIC) == 0, (
        "an empty discovery must leave the lockfile counter at zero"
    )
    assert not metrics.snapshot(), (
        "an empty discovery must record no metric series at all"
    )


def test_discover_tracked_lockfiles_filters_missing_manifests(tmp_path: Path) -> None:
    """Only tracked lockfiles next to Cargo.toml files are returned."""
    root_manifest = tmp_path / "Cargo.toml"
    root_manifest.write_text("[workspace]\n", encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")
    nested = tmp_path / "tests" / "ui_lints"
    nested.mkdir(parents=True)
    (nested / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    (nested / "Cargo.lock").write_text("", encoding="utf-8")
    target = tmp_path / "target" / "debug"
    target.mkdir(parents=True)
    (target / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    (target / "Cargo.lock").write_text("", encoding="utf-8")

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        assert command == ("git", "ls-files", "**/Cargo.lock", "Cargo.lock"), (
            "discovery must query git for both root and glob lockfile paths"
        )
        assert cwd == tmp_path, "git ls-files must run in the workspace root"
        assert env is None, "discovery must not inject a custom git environment"
        return (
            0,
            (
                "Cargo.lock\n"
                "tests/ui_lints/Cargo.lock\n"
                "target/debug/Cargo.lock\n"
                "orphan/Cargo.lock\n"
            ),
            "",
        )

    result = lockfile.discover_tracked_lockfiles(tmp_path, runner)
    expected = (
        tmp_path / "Cargo.lock",
        nested / "Cargo.lock",
    )
    assert result == expected, (
        "only manifest-adjacent, non-target lockfiles should be returned; "
        f"expected {expected!r}, got {result!r}"
    )


def test_discover_tracked_lockfiles_ignores_untracked_on_disk(
    tmp_path: Path,
) -> None:
    """Discovery trusts ``git ls-files`` alone and never globs the filesystem.

    An untracked ``Cargo.lock`` sits on disk beside a valid manifest, so the
    only reason it must be excluded is that ``git ls-files`` does not report it.
    This pins the simpler, git-driven discovery path after the redundant
    ``rglob`` filesystem pass was removed (issue #83): a lockfile absent from
    git output is never rediscovered by walking the tree.
    """
    tracked = tmp_path / "tracked"
    tracked.mkdir()
    (tracked / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    (tracked / "Cargo.lock").write_text("", encoding="utf-8")
    untracked = tmp_path / "untracked"
    untracked.mkdir()
    (untracked / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    (untracked / "Cargo.lock").write_text("", encoding="utf-8")

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        assert command == ("git", "ls-files", "**/Cargo.lock", "Cargo.lock"), (
            f"discovery must invoke git ls-files; got {command!r}"
        )
        assert cwd == tmp_path, f"git must run in the workspace root; got {cwd!r}"
        return 0, "tracked/Cargo.lock\n", ""

    # Use the real filesystem manifest probe so both manifests genuinely exist;
    # the untracked lockfile is excluded solely because git omitted it.
    result = lockfile.discover_tracked_lockfiles(tmp_path, runner)

    assert result == (tracked / "Cargo.lock",), (
        "discovery must return only git-tracked lockfiles and must not glob the "
        f"filesystem for the untracked one; got {result!r}"
    )


def test_discover_tracked_lockfiles_accepts_manifest_probe(
    tmp_path: Path,
) -> None:
    """Manifest filtering is delegated to the injected probe."""
    probed: list[Path] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        return 0, "Cargo.lock\nnested/Cargo.lock\n", ""

    def manifest_exists(manifest_path: Path) -> bool:
        """Record the probe; accept Cargo.toml whose parent is not named nested."""
        probed.append(manifest_path)
        return (
            manifest_path.name == "Cargo.toml" and manifest_path.parent.name != "nested"
        )

    result = lockfile.discover_tracked_lockfiles(
        tmp_path,
        runner,
        manifest_exists=manifest_exists,
    )

    assert result == (tmp_path / "Cargo.lock",), (
        "the probe-accepted lockfile must be the only result"
    )
    assert probed == [tmp_path / "Cargo.toml", tmp_path / "nested" / "Cargo.toml"], (
        "the probe must be consulted for each candidate's adjacent manifest"
    )


@pytest.mark.parametrize("emit_observability", [True, False])
def test_discover_tracked_lockfiles_raises_for_non_git_directory(
    tmp_path: Path,
    *,
    emit_observability: bool,
) -> None:
    """Non-git workspaces surface a typed error instead of a silent skip.

    Parametrized over ``emit_observability`` because that flag suppresses only
    success telemetry: the error path stays active either way, so a caller that
    silences discovery logging still cannot mistake a non-git workspace for an
    empty one.
    """
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        return 128, "", "fatal: not a git repository"

    with pytest.raises(
        lockfile.NotAGitRepositoryError, match="is not a git repository"
    ) as excinfo:
        lockfile.discover_tracked_lockfiles(
            tmp_path, runner, emit_observability=emit_observability
        )

    assert excinfo.value.workspace_root == tmp_path, (
        "the failing workspace must be exposed as a structured attribute so "
        "callers need not parse the message"
    )


def test_discover_tracked_lockfiles_raises_on_git_failure(tmp_path: Path) -> None:
    """Git failures other than non-repositories are surfaced to callers."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        return 128, "", "fatal: bad revision"

    with pytest.raises(lockfile.LockfileDiscoveryError, match="bad revision"):
        lockfile.discover_tracked_lockfiles(tmp_path, runner)


def _validate_lockfile_freshness_for_result(
    tmp_path: Path, exit_code: int, stderr: str
) -> lockfile.LockfileFreshness:
    """Run lockfile freshness validation with a fake cargo exit code."""
    manifest = tmp_path / "Cargo.toml"

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        echo_stdout = True if controls is None else controls.echo_stdout
        assert command == (
            "cargo",
            "metadata",
            "--locked",
            "--manifest-path",
            str(manifest),
            "--format-version=1",
        ), "freshness validation must run cargo metadata --locked on the manifest"
        assert cwd == manifest.parent, (
            "cargo metadata must run in the manifest's directory"
        )
        # The probe's stdout is the full metadata document (megabytes on one
        # line); mirroring it to the console breaks CI log capture (#251).
        assert echo_stdout is False, "metadata JSON must not be echoed"
        return exit_code, "", stderr

    return lockfile.validate_lockfile_freshness(manifest, runner)


@pytest.mark.parametrize(
    "case",
    [
        (0, "", lockfile.LockfileFreshness(is_fresh=True)),
        (
            101,
            "the lock file Cargo.lock needs to be updated but --locked was passed",
            lockfile.LockfileFreshness(
                is_fresh=False,
                is_stale=True,
                detail=(
                    "the lock file Cargo.lock needs to be updated but "
                    "--locked was passed"
                ),
            ),
        ),
        (
            101,
            "failed to download registry index",
            lockfile.LockfileFreshness(
                is_fresh=False,
                is_stale=False,
                detail="failed to download registry index",
            ),
        ),
    ],
)
def test_validate_lockfile_freshness_parametrized(
    tmp_path: Path,
    case: tuple[int, str, lockfile.LockfileFreshness],
) -> None:
    """Cargo metadata output determines the lockfile freshness state."""
    exit_code, stderr, expected = case
    actual = _validate_lockfile_freshness_for_result(tmp_path, exit_code, stderr)
    assert actual == expected, (
        "cargo metadata exit code and stderr must map to the expected freshness state"
    )


@given(stdout=_hypothesis_stdout)
def test_no_returned_path_contains_target_component(stdout: str) -> None:
    """No returned lockfile path has 'target' as a relative path component."""
    result = lockfile._lockfiles_with_manifests(
        stdout,
        _HYPOTHESIS_WORKSPACE,
        manifest_exists=lambda _: True,
    )
    for path in result:
        relative_parts = path.relative_to(_HYPOTHESIS_WORKSPACE).parts
        assert "target" not in relative_parts, (
            f"Returned path {path} contains a 'target' component; "
            f"relative parts: {relative_parts}"
        )


@given(stdout=_hypothesis_stdout)
def test_all_returned_paths_have_adjacent_manifest(stdout: str) -> None:
    """Every returned path had manifest_exists approve its adjacent Cargo.toml."""
    approved: set[Path] = set()

    def manifest_exists(manifest_path: Path) -> bool:
        """Approve candidates whose path hash is even."""
        approved_result = hash(manifest_path) % 2 == 0
        if approved_result:
            approved.add(manifest_path)
        return approved_result

    returned = lockfile._lockfiles_with_manifests(
        stdout,
        _HYPOTHESIS_WORKSPACE,
        manifest_exists=manifest_exists,
    )
    for path in returned:
        expected_manifest = path.parent / "Cargo.toml"
        assert expected_manifest in approved, (
            f"Returned path {path} was not approved by manifest_exists; "
            f"adjacent manifest {expected_manifest} not in approved set"
        )


@given(stdout=_hypothesis_stdout)
def test_returned_paths_are_subset_of_git_stdout(stdout: str) -> None:
    """Every returned path corresponds to a non-empty git stdout line."""
    tracked_lines = {line.strip() for line in stdout.splitlines() if line.strip()}
    result = lockfile._lockfiles_with_manifests(
        stdout,
        _HYPOTHESIS_WORKSPACE,
        manifest_exists=lambda _: True,
    )
    for path in result:
        relative = str(path.relative_to(_HYPOTHESIS_WORKSPACE))
        assert relative in tracked_lines, (
            f"Returned path {path} (relative: {relative!r}) "
            f"does not appear in git stdout lines: {tracked_lines!r}"
        )


# ---------------------------------------------------------------------------
# End-to-end discovery invariants (issue #80)
# ---------------------------------------------------------------------------

_tree_entry = st.tuples(
    st.lists(_path_component, min_size=1, max_size=3),  # directory components
    st.booleans(),  # has adjacent Cargo.toml
    st.booleans(),  # appears in git ls-files output
)


def _stub_git_runner(stdout: str) -> cabc.Callable[..., tuple[int, str, str]]:
    """Return a runner producing ``stdout`` for git ls-files."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        del cwd, env
        assert command[:2] == ("git", "ls-files"), (
            "discovery must drive the git ls-files command"
        )
        return 0, stdout, ""

    return runner


def _deduplicate_entries(
    entries: list[tuple[list[str], bool, bool]],
) -> dict[tuple[str, ...], tuple[bool, bool]]:
    """Collapse duplicate directory entries, keeping the first occurrence."""
    seen: dict[tuple[str, ...], tuple[bool, bool]] = {}
    for components, has_toml, tracked in entries:
        seen.setdefault(tuple(components), (has_toml, tracked))
    return seen


def _populate_workspace(
    workspace_root: Path,
    seen_dirs: dict[tuple[str, ...], tuple[bool, bool]],
) -> list[str]:
    """Materialise the workspace tree and return the tracked ls-files lines."""
    tracked_lines: list[str] = []
    for components, (has_toml, tracked) in seen_dirs.items():
        directory = workspace_root.joinpath(*components)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "Cargo.lock").write_text("", encoding="utf-8")
        if has_toml:
            (directory / "Cargo.toml").write_text("", encoding="utf-8")
        if tracked:
            tracked_lines.append("/".join((*components, "Cargo.lock")))
    return tracked_lines


def _assert_output_invariants(
    result: cabc.Sequence[Path],
    workspace_root: Path,
    tracked_lines: list[str],
) -> None:
    """Assert every returned path satisfies the four filtering invariants."""
    for path in result:
        relative = path.relative_to(workspace_root)
        assert path.name == "Cargo.lock", (
            f"discovery must return lockfiles only; got {path}"
        )
        assert "target" not in relative.parts, (
            f"a target subtree must be filtered out; got {path}"
        )
        assert (path.parent / "Cargo.toml").exists(), (
            f"every returned lockfile needs an adjacent manifest; got {path}"
        )
        assert str(relative) in tracked_lines, (
            f"every returned lockfile must appear in git output; got {path}"
        )


def _expected_lockfiles(
    workspace_root: Path,
    seen_dirs: dict[tuple[str, ...], tuple[bool, bool]],
) -> set[Path]:
    """Return the lockfiles discovery must yield for the generated tree."""
    return {
        workspace_root.joinpath(*components, "Cargo.lock")
        for components, (has_toml, tracked) in seen_dirs.items()
        if tracked and has_toml and "target" not in components
    }


@given(entries=st.lists(_tree_entry, max_size=8))
@filesystem_property_settings(max_examples=40)
def test_discover_tracked_lockfiles_invariants(
    entries: list[tuple[list[str], bool, bool]],
) -> None:
    """Discovery output satisfies all four filtering invariants.

    For generated workspace trees (random ``Cargo.lock``/``Cargo.toml``
    placements, ``target/`` subtrees at varying depths) and synthesised
    ``git ls-files`` output, every returned path: ends with ``Cargo.lock``,
    has no ``target`` component, has an adjacent ``Cargo.toml`` on disk, and
    was present in the git output. The result is also complete: every
    tracked lockfile satisfying the invariants is returned.
    """
    with tempfile.TemporaryDirectory(prefix="lading-hypothesis-") as tmp:
        workspace_root = Path(tmp)
        seen_dirs = _deduplicate_entries(entries)
        tracked_lines = _populate_workspace(workspace_root, seen_dirs)
        result = lockfile.discover_tracked_lockfiles(
            workspace_root, _stub_git_runner("\n".join(tracked_lines))
        )
        _assert_output_invariants(result, workspace_root, tracked_lines)
        assert set(result) == _expected_lockfiles(workspace_root, seen_dirs), (
            "discovery must return exactly the tracked manifest-adjacent lockfiles"
        )


# ---------------------------------------------------------------------------
# Metrics instrumentation (issue #91)
# ---------------------------------------------------------------------------


@pytest.fixture
def _metrics_registry() -> cabc.Iterator[None]:
    """Isolate the metric registry for instrumentation tests."""
    metrics.reset()
    yield
    metrics.reset()


def _static_runner(
    exit_code: int, stdout: str, stderr: str
) -> cabc.Callable[..., tuple[int, str, str]]:
    """Return a runner producing a fixed result."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        return exit_code, stdout, stderr

    return runner


@pytest.mark.usefixtures("_metrics_registry")
def test_discovery_records_lockfile_count(tmp_path: Path) -> None:
    """Discovery increments the discovered-lockfiles counter by the count."""
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")

    lockfile.discover_tracked_lockfiles(tmp_path, _static_runner(0, "Cargo.lock\n", ""))

    assert metrics.counter_value(lockfile.DISCOVERED_LOCKFILES_METRIC) == 1, (
        "discovering one lockfile must increment the counter exactly once"
    )


@pytest.mark.usefixtures("_metrics_registry")
def test_discovery_observability_can_be_suppressed(
    tmp_path: Path,
    caplog: LogCaptureFixture,
) -> None:
    """Dry-run discovery returns paths without success telemetry."""
    (tmp_path / "Cargo.toml").write_text("", encoding="utf-8")
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")
    caplog.set_level(logging.INFO, logger=lockfile.__name__)

    discovered = lockfile.discover_tracked_lockfiles(
        tmp_path,
        _static_runner(0, "Cargo.lock\n", ""),
        emit_observability=False,
    )

    assert discovered == (tmp_path / "Cargo.lock",), (
        "discovery should return the tracked root lockfile"
    )
    assert metrics.counter_value(lockfile.DISCOVERED_LOCKFILES_METRIC) == 0, (
        "suppressed observability should not increment the discovery counter"
    )
    assert not any(
        record.message.startswith("Discovered") for record in caplog.records
    ), "suppressed observability should not emit the discovery info log"


@pytest.mark.usefixtures("_metrics_registry")
@pytest.mark.parametrize(
    ("exit_code", "stderr", "expected_state"),
    [
        (0, "", "fresh"),
        (
            101,
            "the lock file needs to be updated but --locked was passed",
            "stale",
        ),
        (101, "unrelated explosion", "failed"),
    ],
)
def test_validation_records_outcome_and_duration(
    tmp_path: Path, exit_code: int, stderr: str, expected_state: str
) -> None:
    """Validation counts each outcome state and observes a duration."""
    lockfile.validate_lockfile_freshness(
        tmp_path / "Cargo.toml", _static_runner(exit_code, "", stderr)
    )

    assert (
        metrics.counter_value(lockfile.VALIDATE_METRIC, outcome=expected_state) == 1
    ), f"the {expected_state!r} outcome must be counted exactly once"
    assert metrics.duration_stats(lockfile.VALIDATE_DURATION_METRIC).count == 1, (
        "validation must record exactly one duration observation"
    )


@pytest.mark.usefixtures("_metrics_registry")
@pytest.mark.parametrize(
    ("stderr", "expected_reason"),
    [
        ("fatal: not a git repository", "not_git"),
        ("fatal: bad revision", "git_error"),
    ],
)
def test_discovery_failures_record_bounded_outcome(
    tmp_path: Path, stderr: str, expected_reason: str
) -> None:
    """Each discovery failure increments the bounded failure counter once."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Fail every git call with the parametrised stderr message."""
        return 128, "", stderr

    with pytest.raises(lockfile.LockfileDiscoveryError):
        lockfile.discover_tracked_lockfiles(tmp_path, runner)

    assert (
        metrics.counter_value(lockfile.DISCOVERY_FAILURE_METRIC, reason=expected_reason)
        == 1
    ), f"discovery failure should be counted under reason={expected_reason!r}"
