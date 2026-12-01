"""Discover Cargo workspaces and derive publication plans.

PublicationPlanning exposes an explicit discovery operation for the
coordinator and a separate plan query over a supplied graph. Checked
discovery uses locked metadata and the configured diagnostic redactor.
"""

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


@dc.dataclass(frozen=True, slots=True)
class PublicationPlanning:
    """What it takes to plan publication, so it can be done at either point."""

    configuration: config_module.LadingConfig
    workspace_root: Path
    # Discovery must not update Cargo.lock when digests are expected.
    locked: bool = False
    # Runs workspace discovery when this plan has to discover it, so metadata
    # output passes through the same redaction as every other command.
    runner: CommandRunner | None = None
    redact: cabc.Callable[[str], str] = str

    def discover_workspace(self) -> workspace_module.WorkspaceGraph:
        """Discover the current workspace with the configured Cargo runner.

        CargoMetadataError from the workspace loader propagates to the caller.

        Returns
        -------
        WorkspaceGraph
            A fresh workspace graph, discovered with locked Cargo when requested.

        Raises
        ------
        WorkspaceModelError
            If the workspace root or graph is unusable.
        """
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

    def plan_from(
        self, workspace: workspace_module.WorkspaceGraph
    ) -> publish_plan.PublishPlan:
        """Derive the publish plan from an already-discovered graph.

        PublishPlanError from the planner propagates to the caller.

        Returns
        -------
        PublishPlan
            The publish plan for the supplied graph and configuration.
        """
        return publish_plan.plan_publication(
            workspace, self.configuration, workspace_root=self.workspace_root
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
