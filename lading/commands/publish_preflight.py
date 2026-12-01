"""Pre-flight checks for publish command workflows.

``publish_preflight`` contains the local validation work that runs before the
publish pipeline packages or uploads crates. It builds the cargo environment,
runs configured auxiliary build commands, and executes cargo check/test
commands with the publish pre-flight configuration.

A caller that has already verified the workspace can suppress the auxiliary
builds and the cargo check/test pair through
:mod:`lading.commands.publish_skip`; the lockfile freshness guard still runs.
The working-tree guard is a separate stage in
:mod:`lading.commands.publish_worktree`, called by ``publish.run`` before this
module and independently of the skip.

The publish command calls :func:`_run_preflight_checks` before planning and
dispatching publication. The function returns ``None`` when every check passes
and raises :class:`lading.commands.publish_errors.PublishPreflightError` when a
required check fails.

The Cargo lockfile freshness step is a separate, colocated policy module,
:mod:`lading.commands.publish_lockfile_preflight`; this module owns the cargo
and git command orchestration and binds the lockfile inspection port for it.

Examples
--------
```python
from pathlib import Path

from lading.commands.publish_preflight import PreflightRequest, _run_preflight_checks

_run_preflight_checks(Path("."), PreflightRequest(configuration=config))
```
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import tempfile
import time
import typing as typ
from pathlib import Path

from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.lockfile_repository import CargoLockfileInspectionRepository
from lading.commands.publish_diagnostics import _append_compiletest_diagnostics
from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_execution import command_runner as select_command_runner
from lading.commands.publish_lockfile_preflight import _validate_lockfile_freshness
from lading.commands.publish_preflight_arguments import (
    _apply_compiletest_externs,
    _build_test_arguments,
    _CargoPreflightOptions,
    _compose_preflight_arguments,
    _preflight_argument_sets,
)
from lading.commands.publish_preflight_arguments import (
    _normalize_test_excludes as _normalize_test_excludes,
)
from lading.commands.publish_skip import SkipPreflightDecision, resolve_skip_preflight
from lading.utils import metrics
from lading.utils.log_redaction import protect_process_logging
from lading.utils.process import append_detail, command_detail, selected_command_output
from lading.utils.redaction import ordered_secrets, redact_text, registry_token_values
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    from lading.commands.lockfile_repository import LockfileInspectionRepository
    from lading.config import LadingConfig, PreflightConfig
    from lading.runtime import CommandRunner
    from lading.utils.secret_scope import SecretScope


LOGGER = logging.getLogger(__name__)


def _build_preflight_environment(
    overrides: tuple[tuple[str, str], ...],
) -> dict[str, str]:
    """Return the base environment for publish pre-flight commands."""
    env = dict(os.environ)
    env.update(overrides)
    return env


@dc.dataclass(frozen=True, slots=True)
class _PreflightCommandContext:
    """Runner, environment and redaction for the pre-flight commands."""

    runner: CommandRunner
    env: cabc.Mapping[str, str] | None
    scope: SecretScope | None = None

    @property
    def redact(self) -> cabc.Callable[[str], str]:
        """Use the live scope so a command may teach it additional values."""
        return str if self.scope is None else self.scope.redact

    def hidden(self) -> tuple[str, ...]:
        """Return current secrets plus registry tokens in ``env``, longest first."""
        if self.scope is None:
            return ()
        return ordered_secrets((
            *self.scope.secrets,
            *registry_token_values(self.env or {}),
        ))


def _run_aux_build_commands(
    workspace_root: Path,
    commands: tuple[tuple[str, ...], ...],
    *,
    context: _PreflightCommandContext,
) -> None:
    """Execute auxiliary build commands prior to cargo pre-flight runs.

    A failed command's own arguments appear in the error and the log, so both
    are scrubbed of known secrets before either is emitted.

    Raises
    ------
    PublishPreflightError
        If an auxiliary command exits non-zero.
    """
    for command in commands:
        exit_code, stdout, stderr = context.runner(
            command, cwd=workspace_root, env=context.env
        )
        if exit_code != 0:
            hidden = context.hidden()
            rendered = redact_text(" ".join(command), hidden)
            message = append_detail(
                f"Auxiliary build command failed with exit code {exit_code}: "
                f"{rendered}",
                command_detail(stdout, stderr, secrets=hidden),
                separator="; ",
                secrets=hidden,
            )
            LOGGER.error(message)
            raise PublishPreflightError(message)


PREFLIGHT_METRIC = "publish.preflight"
PREFLIGHT_DURATION_METRIC = "publish.preflight.duration"

SKIPPED_BUILD_CHECKS_MESSAGE = (
    "Skipping the publish pre-flight auxiliary builds, cargo check and cargo "
    "test at the request of %s. The Cargo.lock freshness check still ran."
)


def _lockfile_repository(
    runner: CommandRunner,
    env: cabc.Mapping[str, str],
    redact: cabc.Callable[[str], str],
) -> LockfileInspectionRepository:
    """Bind the lockfile inspection port to ``runner`` and ``env``."""
    return CargoLockfileInspectionRepository(runner=runner, env=env, redact=redact)


def _run_cargo_build_checks(
    workspace_root: Path,
    preflight_config: PreflightConfig,
    *,
    context: _PreflightCommandContext,
) -> None:
    """Run the pre-flight cargo check and cargo test in a throwaway target dir."""
    with tempfile.TemporaryDirectory(prefix="lading-preflight-target-") as target:
        target_path = Path(target)
        unit_tests_only = preflight_config.unit_tests_only
        check_arguments, test_arguments = _preflight_argument_sets(
            target_path, unit_tests_only=unit_tests_only
        )
        _run_cargo_preflight(
            workspace_root,
            "check",
            runner=context.runner,
            options=_CargoPreflightOptions(
                extra_args=check_arguments,
                env=context.env,
                redact=context.redact,
            ),
        )
        test_env = _apply_compiletest_externs(
            context.env or {},
            preflight_config.compiletest_externs,
            workspace_root=workspace_root,
        )
        _run_cargo_preflight(
            workspace_root,
            "test",
            runner=context.runner,
            options=_CargoPreflightOptions(
                extra_args=test_arguments,
                test_excludes=preflight_config.test_exclude,
                unit_tests_only=unit_tests_only,
                env=test_env,
                diagnostics_tail_lines=preflight_config.stderr_tail_lines,
                redact=context.redact,
            ),
        )


def _record_preflight_metrics(
    decision: SkipPreflightDecision, elapsed_seconds: float
) -> None:
    """Record how the pre-flight resolved and how long it took."""
    mode = "skipped" if decision.skip else "executed"
    metrics.increment_counter(PREFLIGHT_METRIC, mode=mode, source=str(decision.source))
    metrics.observe_duration(
        PREFLIGHT_DURATION_METRIC,
        elapsed_seconds,
        mode=mode,
        source=str(decision.source),
    )


@dc.dataclass(frozen=True, slots=True)
class PreflightRequest:
    """Inputs for one publish pre-flight run.

    Parameters
    ----------
    configuration:
        The active configuration, whose ``[preflight]`` table supplies the
        pre-flight settings.
    runner:
        Optional command runner; defaults to the publish command's own.
    clock:
        Monotonic clock used to time the run for the duration metric. Injected
        so a test can assert the recorded duration rather than observe the
        wall clock.
    skip:
        Optional explicit decision, with its provenance, about skipping the
        auxiliary builds and the cargo check/test pair. When ``None`` the
        ``[preflight] skip`` setting decides.
    secrets:
        Known secret values to keep out of failure messages that quote a
        command's arguments.
    scope : SecretScope | None
        Parent scope for a checked publish. It receives values learned from
        auxiliary commands and their environment overrides.

    Examples
    --------
    >>> from lading.config import LadingConfig
    >>> PreflightRequest(configuration=LadingConfig()).skip is None
    True
    """

    configuration: LadingConfig
    runner: CommandRunner | None = None
    clock: cabc.Callable[[], float] = time.perf_counter
    skip: SkipPreflightDecision | None = None
    secrets: tuple[str, ...] | None = None
    scope: SecretScope | None = dc.field(default=None, repr=False)


def _run_preflight_checks(workspace_root: Path, request: PreflightRequest) -> None:
    """Run the pre-flight, hiding known and override-supplied registry tokens.

    With ``request.secrets`` set (a digest-checked run), messages built from
    captured output also hide any registry token the pre-flight's own
    environment overrides carry. See :func:`_run_checks` for the checks.
    """
    if request.secrets is None and request.scope is None:
        _run_checks(workspace_root, request)
        return
    overrides = request.configuration.preflight.env_overrides
    hidden = (*(request.secrets or ()), *registry_token_values(dict(overrides)))
    with (
        use_secrets(hidden, parent=request.scope) as scope,
        protect_process_logging(scope),
    ):
        _run_checks(workspace_root, request, scope=scope)


def _run_checks(
    workspace_root: Path,
    request: PreflightRequest,
    *,
    scope: SecretScope | None = None,
) -> None:
    """Execute publish pre-flight checks for ``workspace_root``.

    This is the composition root for lockfile inspection: it binds
    :class:`CargoLockfileInspectionRepository` to the selected command runner
    and the pre-flight base environment (issue #82), so the freshness domain
    step runs through the port without holding a raw runner. The freshness
    policy itself lives in
    :mod:`lading.commands.publish_lockfile_preflight`; tests inject a port
    double at its :func:`_validate_lockfile_freshness` seam instead.

    ``request.skip`` suppresses the compilation-heavy checks only. The
    lockfile freshness guard is a publication-correctness check worth one
    ``cargo metadata`` call rather than a repeat of a caller's test run, so it
    always executes; the auxiliary builds exist to support the cargo checks,
    so they are skipped alongside them.

    The ``publish.preflight`` counter and duration observation time this
    function alone. The working-tree guard is a separate stage that
    :func:`lading.commands.publish.run` calls before this one, so a slow or
    failing ``git status`` is excluded from these metrics.
    """
    started_at = request.clock()
    command_runner = select_command_runner(scope, None, request.runner)
    preflight_config = request.configuration.preflight
    base_env = _build_preflight_environment(preflight_config.env_overrides)
    context = _PreflightCommandContext(command_runner, base_env, scope)
    decision = resolve_skip_preflight(request.skip, configured=preflight_config.skip)
    try:
        if decision.skip:
            _validate_lockfile_freshness(
                workspace_root,
                repository=_lockfile_repository(
                    command_runner, base_env, context.redact
                ),
            )
            LOGGER.info(
                SKIPPED_BUILD_CHECKS_MESSAGE,
                decision.source.description,
            )
            return

        _run_aux_build_commands(
            workspace_root,
            preflight_config.aux_build,
            context=context,
        )
        _validate_lockfile_freshness(
            workspace_root,
            repository=_lockfile_repository(command_runner, base_env, context.redact),
        )
        _run_cargo_build_checks(
            workspace_root,
            preflight_config,
            context=context,
        )
    finally:
        _record_preflight_metrics(decision, request.clock() - started_at)


def _run_cargo_preflight(
    workspace_root: Path,
    subcommand: typ.Literal["check", "test"],
    *,
    runner: CommandRunner,
    options: _CargoPreflightOptions,
) -> None:
    """Run ``cargo <subcommand>`` inside ``workspace_root``."""
    arguments = list(options.extra_args)
    if subcommand == "test":
        arguments = _build_test_arguments(arguments, options)
    exit_code, stdout, stderr = runner(
        ("cargo", subcommand, *arguments),
        cwd=workspace_root,
        env=options.env,
    )
    if exit_code != 0:
        message = _build_cargo_error_message(
            subcommand,
            CargoSubprocessResult(exit_code, stdout, stderr),
            redact=options.redact,
        )
        if options.diagnostics_tail_lines is not None:
            message = _append_compiletest_diagnostics(
                message,
                (stdout, stderr),
                tail_lines=options.diagnostics_tail_lines,
                redact=options.redact,
            )
        LOGGER.error(message)
        raise PublishPreflightError(message)


def _build_cargo_error_message(
    subcommand: str,
    result: CargoSubprocessResult,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> str:
    """Return a consistent failure message for cargo pre-flight commands."""
    return append_detail(
        f"Pre-flight cargo {subcommand} failed with exit code {result.exit_code}",
        redact(selected_command_output(result.stdout, result.stderr)).strip(),
    )


__all__ = [
    "_CargoPreflightOptions",
    "_build_test_arguments",
    "_compose_preflight_arguments",
    "_run_cargo_preflight",
    "_run_preflight_checks",
]
