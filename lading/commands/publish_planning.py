"""Load the workspace and derive the locked or ordinary publication plan."""

import contextlib
import dataclasses as dc
import typing as typ
from functools import partial
from pathlib import Path

from lading import config as config_module
from lading import workspace as workspace_module
from lading.commands import publish_plan
from lading.workspace import metadata as metadata_module

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.runtime import CommandRunner


@dc.dataclass(slots=True)
class PublicationPlanning:
    """What it takes to plan publication, so it can be done at either point."""

    workspace: workspace_module.WorkspaceGraph | None
    configuration: config_module.LadingConfig
    workspace_root: Path
    # Discovery must not update Cargo.lock when digests are expected.
    locked: bool = False
    # Runs workspace discovery when this plan has to discover it, so metadata
    # output passes through the same redaction as every other command.
    runner: CommandRunner | None = None
    redact: cabc.Callable[[str], str] = str
    _discovered: workspace_module.WorkspaceGraph | None = dc.field(
        default=None, init=False, repr=False
    )

    def load_and_cache_workspace(self) -> workspace_module.WorkspaceGraph:
        """Use the supplied graph or discover and cache one for this planning phase."""
        if self.workspace is not None:
            return self.workspace
        if self._discovered is None:
            self._discovered = self._discover()
        return self._discovered

    def _discover(self) -> workspace_module.WorkspaceGraph:
        """Discover from the root without changing the checked lockfile."""
        runner_scope = (
            contextlib.nullcontext()
            if self.runner is None
            else metadata_module.use_command_runner(self.runner)
        )
        load = workspace_module.load_workspace
        discover = (
            partial(load, locked=True, redact=self.redact) if self.locked else load
        )
        try:
            with runner_scope:
                return discover(self.workspace_root)
        except FileNotFoundError as exc:  # pragma: no cover - defensive
            message = f"Workspace root not found: {self.workspace_root}"
            raise workspace_module.WorkspaceModelError(message) from exc

    def plan(self) -> publish_plan.PublishPlan:
        """Plan publication for the workspace (discovering it when needed)."""
        return publish_plan.plan_publication(
            self.load_and_cache_workspace(),
            self.configuration,
            workspace_root=self.workspace_root,
        )


def load_publication_configuration(
    configuration: config_module.LadingConfig | None, workspace_root: Path
) -> config_module.LadingConfig:
    """Return the active configuration, loading it from disk when required."""
    if configuration is None:
        try:
            configuration = config_module.current_configuration()
        except config_module.ConfigurationNotLoadedError:
            configuration = config_module.load_configuration(workspace_root)
    return configuration
