"""The state one ``lading publish`` run carries between its stages."""

import dataclasses as dc
import typing as typ

from lading.commands import publish_preflight, publish_worktree

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from lading import config as config_module
    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_options import PublishOptions
    from lading.commands.publish_outcomes import PublishLedger
    from lading.commands.publish_plan import PublishPlan
    from lading.runtime import CommandRunner
    from lading.runtime.redacting_runner import CargoCredentialHomes
    from lading.utils.secret_scope import SecretScope


@dc.dataclass(frozen=True, slots=True)
class PreparedPublication:
    """What preparation hands to staging and dispatch.

    Attributes
    ----------
    configuration : config_module.LadingConfig
        The loaded lading configuration.
    plan : PublishPlan
        The crates to publish, in order.
    verifier : ArchiveVerifier | None
        The archive verifier of a digest run, otherwise ``None``.
    ledger : PublishLedger
        The record of each crate's outcome.
    """

    configuration: config_module.LadingConfig
    plan: PublishPlan
    verifier: ArchiveVerifier | None
    ledger: PublishLedger


@dc.dataclass(frozen=True, slots=True)
class PublicationRun:
    """The stable inputs and live display redactor for one run.

    Attributes
    ----------
    root : Path
        The workspace root.
    options : PublishOptions
        The options of this publish run.
    runner : CommandRunner
        The runner every subprocess of the run goes through.
    scope : SecretScope | None
        The secrets seen so far, when redaction is on.
    cargo_home : CargoCredentialHomes | Path | None
        The Cargo home or homes that hold credentials.
    """

    root: Path
    options: PublishOptions
    runner: CommandRunner
    scope: SecretScope | None
    cargo_home: CargoCredentialHomes | Path | None

    @property
    def redact(self) -> cabc.Callable[[str], str]:
        """Keep diagnostics current as subprocesses add to the scope.

        Returns
        -------
        cabc.Callable[[str], str]
            The scope's redactor, or ``str`` when there is no scope.
        """
        return str if self.scope is None else self.scope.redact


def check_working_tree(
    root: Path, runner: CommandRunner, configuration: config_module.LadingConfig
) -> None:
    """Run the worktree guard with the configured pre-flight environment.

    Parameters
    ----------
    root : Path
        The workspace root to inspect.
    runner : CommandRunner
        The runner for the guard's Git commands.
    configuration : config_module.LadingConfig
        The configuration whose pre-flight environment overrides apply.
    """
    publish_worktree._verify_clean_working_tree(
        root,
        runner=runner,
        env=publish_preflight._build_preflight_environment(
            configuration.preflight.env_overrides
        ),
    )
