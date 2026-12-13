"""Regenerate Cargo lockfiles and report failures across all manifests.

This module invokes ``cargo update --workspace`` for each validated manifest,
records partial successes, and aggregates multiple failures after every target
has been attempted. It reuses path validation and the shared regeneration error
from :mod:`lading.commands.bump_lockfile_paths`.

Examples
--------
Regenerate the root and one configured nested lockfile with an injected runner:

```python
regenerate_lockfiles(
    workspace_root,
    ("fixtures/example/Cargo.toml",),
    runner=runner,
)
```
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import shlex
import time
import typing as typ
from pathlib import Path

from lading.commands.bump_lockfile_paths import (
    LockfileRegenerationError,
    resolve_manifest_paths,
)
from lading.runtime import (
    CommandPreparationError,
    CommandRunner,
    CommandSpawnError,
    subprocess_runner,
)
from lading.utils import metrics
from lading.utils.process import with_detail

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from lading.commands.bump_lockfile_planning import LockfilePlan

_LOGGER = logging.getLogger(__name__)

# Metric names (issue #91); documented in docs/developers-guide.md.
REGENERATE_METRIC = "lockfile.regenerate"
REGENERATE_DURATION_METRIC = "lockfile.regenerate.duration"


def regenerate_lockfiles(
    workspace_root: Path,
    lockfile_manifests: cabc.Sequence[str],
    *,
    runner: CommandRunner | None = None,
    clock: cabc.Callable[[], float] = time.perf_counter,
) -> tuple[Path, ...]:
    """Regenerate Cargo lockfiles for root and configured manifests.

    Parameters
    ----------
    workspace_root : Path
        Absolute path to the Cargo workspace root.
    lockfile_manifests : Sequence[str]
        Configured manifest paths relative to *workspace_root*. The workspace
        root ``Cargo.toml`` is always prepended and de-duplicated.
    runner : CommandRunner or None, optional
        Callable used to invoke ``cargo``. Defaults to
        :func:`lading.runtime.subprocess_runner` when ``None``.
    clock : Callable[[], float], optional
        Monotonic clock used for logging and duration metrics. Defaults to
        :func:`time.perf_counter`; tests may inject a deterministic clock.

    Returns
    -------
    tuple[Path, ...]
        Paths to every ``Cargo.lock`` file that was regenerated, in manifest
        execution order.

    Raises
    ------
    LockfileRegenerationError
        If any configured manifest path is invalid (outside the workspace or
        not named ``Cargo.toml``), or — after every manifest has been
        attempted — if ``cargo update --workspace`` failed. When only one
        manifest was attempted, the original cargo error is re-raised
        unchanged. When more than one manifest was attempted, one aggregated
        error is raised whose message lists each failed manifest with a
        repair command.

    Notes
    -----
    **Partial-update semantics:** regeneration is not atomic and successful
    updates are not rolled back when a later manifest fails. Every manifest
    is attempted (issue #84), so a single cargo failure does not leave
    unrelated lockfiles silently stale. How the failure surfaces depends on
    how many manifests were *attempted*, not on how many lockfiles were
    regenerated: when one manifest was attempted, its original cargo error is
    re-raised unchanged, needing no disambiguation; when multiple manifests
    were attempted, the aggregated error tells the operator exactly which
    lockfiles still need repair and how.

    Examples
    --------
    A successful stub runner returns the root and configured lockfile paths:

    ```python
    def runner(command, **kwargs):
        return 0, "", ""

    root = Path("/workspace")
    paths = regenerate_lockfiles(
        root,
        ("fixtures/minimal/Cargo.toml",),
        runner=runner,
    )
    [path.as_posix() for path in paths]
    # ["/workspace/Cargo.lock", "/workspace/fixtures/minimal/Cargo.lock"]
    ```
    """
    command_runner = subprocess_runner if runner is None else runner
    started_at = clock()
    try:
        try:
            manifests = resolve_manifest_paths(workspace_root, lockfile_manifests)
        except LockfileRegenerationError:
            metrics.increment_counter(
                REGENERATE_METRIC,
                outcome="failed",
                cause="validation",
            )
            raise
        _LOGGER.info("Regenerating %d Cargo lockfile(s)", len(manifests))
        regeneration = _Regeneration(
            workspace_root=workspace_root, runner=command_runner, clock=clock
        )
        lockfiles = _regenerate_manifests(manifests, regeneration)
    finally:
        elapsed = clock() - started_at
        metrics.observe_duration(REGENERATE_DURATION_METRIC, elapsed)
    _LOGGER.info(
        "Regenerated %d Cargo lockfile(s) in %.3fs",
        len(lockfiles),
        elapsed,
    )
    return tuple(lockfiles)


def regenerate_planned(
    plan: LockfilePlan,
    *,
    runner: CommandRunner | None = None,
    clock: cabc.Callable[[], float] = time.perf_counter,
    environ: cabc.Mapping[str, str] | None = None,
) -> tuple[Path, ...]:
    """Regenerate the lockfiles named by a validated plan.

    Parameters
    ----------
    plan : LockfilePlan
        Destination plan built during bump preparation. Its manifests are the
        effective workspace roots; no rediscovery happens here.
    runner : CommandRunner | None
        Callable used to invoke ``cargo``. Defaults to
        :func:`lading.runtime.subprocess_runner`.
    clock : cabc.Callable[[], float], optional
        Monotonic clock for logging and duration metrics.

    Returns
    -------
    tuple[Path, ...]
        The validated lockfile destinations, in plan order.

    Raises
    ------
    LockfileRegenerationError
        If the Cargo-relevant environment differs from the environment the plan
        was validated against, or after every manifest has been attempted, if
        any ``cargo update`` failed. When only one manifest was attempted, its
        original cargo error is re-raised unchanged; when more than one was
        attempted, one aggregated error lists each manifest and its repair
        command.

    Notes
    -----
    Regeneration is not a transaction. Manifest versions are already written
    when this runs, and successful updates are not rolled back when a later
    manifest fails. Validation happened before the first write; an error here
    is an execution failure, not a rejected plan.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised after attempt-all aggregation
    _require_unchanged_environment(plan, environ)
    command_runner = subprocess_runner if runner is None else runner
    started_at = clock()
    try:
        _LOGGER.info("Regenerating %d Cargo lockfile(s)", len(plan.manifests))
        regeneration = _Regeneration(
            workspace_root=plan.root,
            runner=command_runner,
            clock=clock,
            environ=environ,
        )
        _regenerate_manifests(plan.manifests, regeneration)
    finally:
        metrics.observe_duration(REGENERATE_DURATION_METRIC, clock() - started_at)
    return plan.lockfiles


_ENVIRONMENT_KEYS: typ.Final[tuple[str, ...]] = (
    "CARGO_HOME",
    "CARGO_RESOLVER_LOCKFILE_PATH",
)


def _require_unchanged_environment(
    plan: LockfilePlan,
    environ: cabc.Mapping[str, str] | None,
) -> None:
    """Refuse regeneration when the Cargo environment changed after planning."""
    if plan.environ is None:
        return
    current = os.environ if environ is None else environ
    changed = [
        name
        for name in _ENVIRONMENT_KEYS
        if current.get(name) != plan.environ.get(name)
    ]
    if changed:
        settings = (
            f"Restore the validated Cargo settings ({', '.join(changed)}) and "
            f"run from {plan.root}; the manifests may already carry the target "
            "version, so a same-version rerun would skip regeneration. Repair "
            "each planned lockfile with:"
        )
        commands = "\n".join(
            f"  cargo update --workspace --manifest-path {shlex.quote(str(manifest))}"
            for manifest in plan.manifests
        )
        message = f"{settings}\n{commands}"
        raise LockfileRegenerationError(message)


def _regenerate_manifests(
    manifests: tuple[Path, ...],
    regeneration: _Regeneration,
) -> list[Path]:
    """Attempt every manifest, record the outcome, and raise any aggregate."""
    lockfiles, failures = _collect_lockfile_results(manifests, regeneration)
    _record_regeneration_results(lockfiles, failures)
    if failures:
        _raise_aggregated_failure(manifests, failures)
    return lockfiles


def _collect_lockfile_results(
    manifests: tuple[Path, ...],
    regeneration: _Regeneration,
) -> tuple[list[Path], list[tuple[Path, LockfileRegenerationError]]]:
    """Attempt every manifest and partition the outcomes into a pair."""
    lockfiles: list[Path] = []
    failures: list[tuple[Path, LockfileRegenerationError]] = []
    for manifest in manifests:
        result = _attempt_single_lockfile_update(manifest, regeneration)
        if result.error is not None:
            failures.append((manifest, result.error))
        elif result.lockfile is not None:
            lockfiles.append(result.lockfile)
    return lockfiles, failures


def _record_regeneration_results(
    lockfiles: cabc.Sequence[Path],
    failures: cabc.Sequence[tuple[Path, LockfileRegenerationError]],
) -> None:
    """Record bounded success and failure counters for one regeneration run."""
    metrics.increment_counter(
        REGENERATE_METRIC,
        amount=len(lockfiles),
        outcome="success",
        cause="none",
    )
    for _, error in failures:
        metrics.increment_counter(
            REGENERATE_METRIC,
            outcome="failed",
            cause=_regeneration_failure_cause(error),
        )


def _regeneration_failure_cause(error: LockfileRegenerationError) -> str:
    """Return the bounded operational cause label for a regeneration error."""
    match error.__cause__:
        case CommandPreparationError():
            return "command_preparation"
        case CommandSpawnError():
            return "command_spawn"
        case ValueError():
            return "runner_value"
        case _:
            return "cargo_exit"


def _raise_aggregated_failure(
    manifests: tuple[Path, ...],
    failures: cabc.Sequence[tuple[Path, LockfileRegenerationError]],
) -> typ.NoReturn:
    """Raise the appropriate error for one or more failed manifests."""
    if len(manifests) == 1:
        raise failures[0][1]
    cause = failures[0][1].__cause__ or failures[0][1]
    raise LockfileRegenerationError(
        _build_aggregate_failure_message(failures)
    ) from cause


def _build_aggregate_failure_message(
    failures: cabc.Sequence[tuple[Path, LockfileRegenerationError]],
) -> str:
    """Return the aggregated operator-facing regeneration failure message."""
    header = (
        f"Cargo lockfile regeneration failed for {len(failures)} manifest(s). "
        "Manifests already carry the new version, so the workspace is "
        "inconsistent until each lockfile below is repaired:"
    )
    lines = [header]
    for manifest, error in failures:
        lines.append(f"- {error}")
        quoted_manifest = shlex.quote(str(manifest))
        lines.append(f"  cargo update --workspace --manifest-path {quoted_manifest}")
    return "\n".join(lines)


@dc.dataclass(frozen=True, slots=True)
class _Regeneration:
    """Inputs shared by one regeneration attempt."""

    workspace_root: Path
    runner: CommandRunner
    clock: cabc.Callable[[], float]
    environ: cabc.Mapping[str, str] | None = None


@dc.dataclass(frozen=True, slots=True)
class _LockfileUpdateResult:
    """Outcome of attempting one manifest's lockfile update."""

    lockfile: Path | None
    error: LockfileRegenerationError | None


def _attempt_single_lockfile_update(
    manifest: Path,
    regeneration: _Regeneration,
) -> _LockfileUpdateResult:
    """Attempt one manifest's lockfile update and return the outcome."""
    manifest_started_at = regeneration.clock()
    _LOGGER.info("Regenerating Cargo lockfile for %s", manifest)
    try:
        _run_workspace_lockfile_update(manifest, regeneration)
    except LockfileRegenerationError as exc:
        # Keep going: attempting the remaining manifests gives the
        # operator one aggregated repair list instead of a re-run per
        # failure (issue #84).
        _LOGGER.exception("Cargo lockfile regeneration failed")
        return _LockfileUpdateResult(lockfile=None, error=exc)
    _LOGGER.info(
        "Regenerated Cargo lockfile for %s in %.3fs",
        manifest,
        regeneration.clock() - manifest_started_at,
    )
    return _LockfileUpdateResult(lockfile=manifest.parent / "Cargo.lock", error=None)


def _run_workspace_lockfile_update(
    manifest_path: Path,
    regeneration: _Regeneration,
) -> None:
    """Invoke cargo for one manifest and surface failures consistently.

    ``regeneration.environ`` is the mapping regeneration validated against;
    passing it to the runner keeps the executed Cargo environment identical to
    the checked one. ``None`` inherits the process environment, which is also
    what validation reads when no explicit mapping is supplied.

    Raises
    ------
    LockfileRegenerationError
        If Cargo cannot be spawned or exits nonzero.
    """
    try:
        exit_code, stdout, stderr = regeneration.runner(
            (
                "cargo",
                "update",
                "--workspace",
                "--manifest-path",
                str(manifest_path),
            ),
            cwd=regeneration.workspace_root,
            env=regeneration.environ,
        )
    except (CommandPreparationError, CommandSpawnError, ValueError) as exc:
        message = f"Cargo lockfile regeneration failed for {manifest_path}: {exc}"
        raise LockfileRegenerationError(message) from exc
    if exit_code != 0:
        message = with_detail(
            "Cargo lockfile regeneration failed for "
            f"{manifest_path} with exit code {exit_code}",
            stdout,
            stderr,
        )
        raise LockfileRegenerationError(message)
