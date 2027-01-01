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
    from lading.commands.publish_release_gate import ProvenanceEvidence
    from lading.runtime import CommandRunner
    from lading.runtime.redacting_runner import CargoCredentialHomes
    from lading.utils.secret_scope import SecretScope


@dc.dataclass(frozen=True, slots=True)
class PreparedPublication:
    """The plan, configuration, verifier, ledger and provenance of one run."""

    configuration: config_module.LadingConfig
    plan: PublishPlan
    verifier: ArchiveVerifier | None
    ledger: PublishLedger
    provenance: ProvenanceEvidence | None = None


@dc.dataclass(frozen=True, slots=True)
class PublicationRun:
    """The stable inputs and live display redactor for one run."""

    root: Path
    options: PublishOptions
    runner: CommandRunner
    scope: SecretScope | None
    cargo_home: CargoCredentialHomes | Path | None

    @property
    def redact(self) -> cabc.Callable[[str], str]:
        """Keep diagnostics current as subprocesses add to the scope."""
        return str if self.scope is None else self.scope.redact

    def check_working_tree(self, configuration: config_module.LadingConfig) -> None:
        """Run the worktree guard with the configured pre-flight environment."""
        publish_worktree._verify_clean_working_tree(
            self.root,
            runner=self.runner,
            env=publish_preflight._build_preflight_environment(
                configuration.preflight.env_overrides
            ),
        )
