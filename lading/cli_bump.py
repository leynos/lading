"""The confined ``lading bump`` entry point, kept out of the CLI facade.

``lading.cli.bump`` validates its flags and delegates here. The workspace graph
is deliberately not loaded before ``bump.run``: that function establishes the
Cargo trust decision and one isolated Cargo session, then discovers the
workspace and regenerates lockfiles through it. Loading the graph in the CLI
would run ``cargo metadata`` before the trust decision existed.
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import typing as typ
from pathlib import Path

from lading import config as config_module
from lading.commands import bump as bump_command
from lading.commands import bump_lockfiles

if typ.TYPE_CHECKING:  # pragma: no cover - typing aid only
    from lading.cli_options import BumpFlags
    from lading.runtime import CommandRunner

__all__ = ["BumpInvocation", "run_bump"]

type ConfigurationScope = contextlib.AbstractContextManager[object]
type ConfigurationLoader = cabc.Callable[
    [Path], tuple[config_module.LadingConfig, ConfigurationScope]
]
type RunnerSelector = cabc.Callable[[], CommandRunner]


@dc.dataclass(frozen=True, slots=True)
class BumpInvocation:
    """The validated bump request plus the seams it runs through.

    Attributes
    ----------
    workspace_root : Path
        Canonical workspace root.
    version : str
        Target semantic version.
    flags : BumpFlags
        The validated bump flags.
    load_configuration : ConfigurationLoader
        Returns the active configuration and the scope that installs it.
    select_runner : RunnerSelector
        Returns the command runner for this invocation.
    """

    workspace_root: Path
    version: str
    flags: BumpFlags
    load_configuration: ConfigurationLoader
    select_runner: RunnerSelector


def run_bump(invocation: BumpInvocation) -> str:
    """Run a confined bump under the active configuration.

    Parameters
    ----------
    invocation : BumpInvocation
        The validated request and the configuration and runner seams.

    Returns
    -------
    str
        The rendered summary of the bump operation.
    """
    flags = invocation.flags
    configuration, configuration_scope = invocation.load_configuration(
        invocation.workspace_root
    )
    active_runner = invocation.select_runner()
    with configuration_scope:
        return bump_command.run(
            invocation.workspace_root,
            invocation.version,
            options=bump_command.BumpOptions(
                dry_run=flags.dry_run,
                diff=flags.diff,
                # Forwarded unresolved: default-resolution against the
                # configuration is the bump command's responsibility, not the
                # CLI adapter's.
                rebuild_lockfiles=flags.rebuild_lockfiles,
                configuration=configuration,
                # The runner travels through the built-in repository rather
                # than a raw BumpOptions field.
                lockfile_repository=bump_lockfiles.CargoLockfileRepository(
                    runner=active_runner
                ),
                trust_workspace_cargo_config=flags.trust_workspace_cargo_config,
                trust_readme_formatter=flags.trust_readme_formatter,
            ),
        )
