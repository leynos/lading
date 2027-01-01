"""Run one Cargo phase of a publication and record what it did.

The publication pipeline and the digest recorder both invoke Cargo inside a
publish run. This module is the seam they share: the flags their invocations
have in common, the timed call that reports to the run's sccache session, and
the outcome-ledger bookkeeping around a phase, and the lifetime of that sccache
session. It decides nothing about which
crates to package or publish; :mod:`lading.commands.publish_pipeline` and
:mod:`lading.commands.publish_digest_record` own that sequencing.
"""

import contextlib
import dataclasses as dc
import time
import typing as typ

from lading.commands import publish_execution
from lading.commands.publish_sccache import create_session
from lading.commands.publish_target_dir import output_flags

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from lading.commands.publish_options import PublishExecutionOptions
    from lading.commands.publish_outcomes import PhaseName, PublishLedger
    from lading.commands.publish_result import PhaseCompletion
    from lading.commands.publish_sccache import SccacheSession
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate


def cargo_flags(options: PublishExecutionOptions, crate_root: Path) -> tuple[str, ...]:
    """Return the flags ``cargo package`` and ``cargo publish`` share.

    Parameters
    ----------
    options : PublishExecutionOptions
        The run's execution flags.
    crate_root : Path
        Directory Cargo runs in, which relative output flags are built against.

    Returns
    -------
    tuple[str, ...]
        ``--allow-dirty``, the locked crates.io flags and the private output
        flags, each only when the run asks for it.
    """
    output = options.archive_output
    return (
        *(("--allow-dirty",) if options.allow_dirty else ()),
        # With digests, a digest only means something against a fixed lockfile
        # and a fixed registry. `--registry crates-io` stops Cargo's own
        # configuration (`[registry] default`) from sending the upload, or the
        # dependency resolution, anywhere lading cannot compare against.
        *(("--locked", "--registry", "crates-io") if options.locked else ()),
        *(output_flags(output, cwd=crate_root) if output is not None else ()),
    )


@contextlib.contextmanager
def sccache_session(
    options: PublishExecutionOptions,
    *,
    runner: CommandRunner,
    workspace_root: Path,
) -> cabc.Generator[SccacheSession | None]:
    """Open the run's sccache session and report on it however the run ends.

    Parameters
    ----------
    options : PublishExecutionOptions
        The run's execution flags, which decide whether reporting is on.
    runner : CommandRunner
        Executes the sccache queries.
    workspace_root : Path
        The workspace the report belongs to.

    Yields
    ------
    SccacheSession or None
        The begun session, or ``None`` when reporting is off.
    """
    session = create_session(options, runner=runner, workspace_root=workspace_root)
    if session is not None:
        session.begin()
    try:
        yield session
    finally:
        if session is not None:
            session.finish()


@dc.dataclass(frozen=True, slots=True)
class CargoContext:
    """What a run's Cargo invocations are executed, timed and reported with.

    Attributes
    ----------
    options : PublishExecutionOptions
        Supplies the run's metric sink.
    runner : CommandRunner
        Executes the command.
    sccache : SccacheSession or None
        Records each invocation when compiler-cache reporting is on.
    clock : Callable[[], float]
        Monotonic clock used to time each call.
    """

    options: PublishExecutionOptions
    runner: CommandRunner
    sccache: SccacheSession | None = None
    clock: cabc.Callable[[], float] = time.perf_counter


def run_recorded_cargo(
    invocation: publish_execution._CargoInvocation, context: CargoContext
) -> publish_execution._TimedCargoResult:
    """Run one timed Cargo invocation and record it with the sccache session.

    Parameters
    ----------
    invocation : publish_execution._CargoInvocation
        The command, its directory and the crate it is timed against.
    context : CargoContext
        The runner, clock, metric sink and sccache session of the run.

    Returns
    -------
    publish_execution._TimedCargoResult
        Exit code, captured streams and elapsed seconds.
    """
    result = publish_execution._run_timed_cargo(
        invocation,
        runner=context.runner,
        clock=context.clock,
        sink=context.options.metric_sink,
    )
    if context.sccache is not None:
        context.sccache.record(
            invocation.crate_name, invocation.subcommand, result.elapsed_seconds
        )
    return result


def begin_phase(
    ledger: PublishLedger | None, crate: WorkspaceCrate, phase: PhaseName
) -> None:
    """Mark a phase in progress when the run owns a ledger."""
    if ledger is not None:
        ledger.begin_phase(crate, phase)


def record_phase(
    ledger: PublishLedger | None,
    crate: WorkspaceCrate,
    phase: PhaseName,
    completion: PhaseCompletion,
) -> None:
    """Record a phase result when the run owns a ledger."""
    if ledger is not None:
        ledger.complete_phase(
            crate, phase, completion.result, registry=completion.registry
        )


def run_workspace_package(
    context: CargoContext,
    staging_root: Path,
    crate_names: cabc.Sequence[str],
    *,
    workspace_root: Path,
) -> publish_execution._TimedCargoResult:
    """Package ``crate_names`` in one ``cargo package``, inside its own session.

    Parameters
    ----------
    context : CargoContext
        The run's Cargo flags, instrumentation switches and command runner.
    staging_root : Path
        The staged workspace Cargo runs in.
    crate_names : Sequence[str]
        The crates to package together.
    workspace_root : Path
        The checkout, which scopes the sccache session.

    Returns
    -------
    publish_execution._TimedCargoResult
        The timed result of the invocation.
    """
    command = (
        "cargo",
        "package",
        *cargo_flags(context.options, staging_root),
        *(token for name in crate_names for token in ("-p", name)),
    )
    invocation = publish_execution._CargoInvocation(command, staging_root, "workspace")
    with sccache_session(
        context.options, runner=context.runner, workspace_root=workspace_root
    ) as sccache:
        return run_recorded_cargo(invocation, dc.replace(context, sccache=sccache))
