"""Shared fake cargo runners and run helpers for outcome tests."""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

from lading.commands import publish
from lading.commands.publish_errors import PublishPreflightError
from lading.commands.publish_outcome_report import PUBLISH_CRATE_METRIC
from lading.utils import metrics

from .conftest import make_config, make_dependency_chain, make_workspace
from .index_missing_outputs import INDEX_MISSING_STDERR_BETA

if typ.TYPE_CHECKING:
    import pytest

    from lading.config import LadingConfig
    from lading.runtime import CaptureControls
    from lading.workspace import WorkspaceGraph

__all__ = [
    "COMPLETED_PREFIX",
    "GROUP_PREFIXES",
    "HEADER_DRY_RUN_DOWNGRADE",
    "HEADER_DRY_RUN_PACKAGE_FAILURE",
    "HEADER_DRY_RUN_SUCCESS",
    "HEADER_LIVE_PARTIAL",
    "HEADER_LIVE_SUCCESS",
    "SUMMARY_PREFIX",
    "CargoScript",
    "RunOptions",
    "assert_counter",
    "cargo_runner",
    "run_publish",
    "summary_messages",
]

SUMMARY_PREFIX = "Publish outcome summary"
COMPLETED_PREFIX = "Publish workflow completed successfully"
GROUP_PREFIXES = (
    "Published (",
    "Dry-run OK (",
    "Already published (",
    "Dry-run downgraded (",
    "Failed (",
    "Not attempted (",
)

HEADER_LIVE_SUCCESS = (
    "Publish outcome summary (live): status=succeeded published=3 "
    "dry_run_ok=0 already_published=0 dry_run_downgraded=0 failed=0 "
    "not_attempted=0"
)
HEADER_LIVE_PARTIAL = (
    "Publish outcome summary (live): status=failed published=1 "
    "dry_run_ok=0 already_published=0 dry_run_downgraded=0 failed=1 "
    "not_attempted=1"
)
HEADER_DRY_RUN_PACKAGE_FAILURE = (
    "Publish outcome summary (dry-run): status=failed published=0 "
    "dry_run_ok=0 already_published=0 dry_run_downgraded=0 failed=1 "
    "not_attempted=2"
)
HEADER_DRY_RUN_DOWNGRADE = (
    "Publish outcome summary (dry-run): status=succeeded published=0 "
    "dry_run_ok=2 already_published=0 dry_run_downgraded=1 failed=0 "
    "not_attempted=0"
)
HEADER_DRY_RUN_SUCCESS = (
    "Publish outcome summary (dry-run): status=succeeded published=0 "
    "dry_run_ok=3 already_published=0 dry_run_downgraded=0 failed=0 "
    "not_attempted=0"
)


def _published_line(crate: str, *, registry: str = "crates-io") -> str:
    """Return Cargo's live-success status line for ``crate``."""
    return f"    Published {crate} v0.1.0 at registry `{registry}`"


class CargoScript(typ.NamedTuple):
    """Failure and interruption instructions for a fake cargo runner."""

    fail_package: frozenset[str] = frozenset()
    fail_publish: frozenset[str] = frozenset()
    index_miss_package: frozenset[str] = frozenset()
    already_published: frozenset[str] = frozenset()
    raise_preflight: frozenset[str] = frozenset()
    interrupt: frozenset[str] = frozenset()
    interrupt_publish: frozenset[str] = frozenset()


def _package_response(crate: str, script: CargoScript) -> tuple[int, str, str]:
    """Return the fake ``cargo package`` result for ``crate``."""
    if crate in script.index_miss_package:
        return 1, "", INDEX_MISSING_STDERR_BETA
    if crate in script.fail_package:
        return 1, "", "packaging failed"
    return 0, "", ""


def _publish_response(
    crate: str,
    command: cabc.Sequence[str],
    script: CargoScript,
    *,
    registry: str,
) -> tuple[int, str, str]:
    """Return the fake ``cargo publish`` result for ``crate``."""
    if crate in script.already_published:
        return (
            101,
            "",
            f"error: crate version `{crate} v0.1.0` is already uploaded",
        )
    if crate in script.fail_publish:
        return 1, "", "publish failed"
    if "--dry-run" in command:
        return 0, "", ""
    return 0, "", _published_line(crate, registry=registry)


def cargo_runner(
    script: CargoScript, *, registry: str = "crates-io"
) -> cabc.Callable[..., tuple[int, str, str]]:
    """Return a fake runner that applies ``script`` per crate and phase."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Simulate one cargo package or publish invocation."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del env, echo_stdout
        crate = "" if cwd is None else cwd.name
        is_interrupted = crate in script.interrupt or (
            command[1] == "publish" and crate in script.interrupt_publish
        )
        if is_interrupted:
            raise KeyboardInterrupt
        if crate in script.raise_preflight:
            message = "cargo could not be spawned"
            raise PublishPreflightError(message)
        if command[1] == "package":
            return _package_response(crate, script)
        return _publish_response(crate, command, script, registry=registry)

    return runner


@dc.dataclass(frozen=True, slots=True)
class RunOptions:
    """Optional inputs for one publish run in these tests."""

    configuration: LadingConfig | None = None
    workspace: WorkspaceGraph | None = None
    summary_json: Path | None = None
    allow_unpublished_workspace_deps: bool = False


def run_publish(
    tmp_path: Path,
    *,
    runner: cabc.Callable[..., tuple[int, str, str]],
    live: bool,
    options: RunOptions | None = None,
) -> str:
    """Run publish against a three-crate chain with the supplied runner."""
    effective = RunOptions() if options is None else options
    root = (tmp_path / "workspace").resolve()
    workspace = effective.workspace
    if workspace is None:
        workspace = make_workspace(root, *make_dependency_chain(root))
    configuration = effective.configuration
    return publish.run(
        root,
        make_config() if configuration is None else configuration,
        workspace,
        options=publish.PublishOptions(
            build_directory=tmp_path / "build",
            command_runner=runner,
            live=live,
            summary_json=effective.summary_json,
            allow_unpublished_workspace_deps=effective.allow_unpublished_workspace_deps,
        ),
    )


def summary_messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the summary header and group lines in capture order."""
    return [
        message
        for message in caplog.messages
        if message.startswith((SUMMARY_PREFIX, *GROUP_PREFIXES))
    ]


def assert_counter(crate: str, outcome: str, *, value: int = 1) -> None:
    """Assert one ``publish.crate`` series value."""
    observed = metrics.counter_value(PUBLISH_CRATE_METRIC, crate=crate, outcome=outcome)
    if observed != value:
        message = f"{crate} must have {value} {outcome} counter, got {observed}"
        raise AssertionError(message)
