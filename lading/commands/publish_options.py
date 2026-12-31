"""Define the options and execution inputs for publication.

PublishOptions is the caller-facing configuration. Validation rejects
incompatible options before the coordinator starts pre-flight. The
coordinator passes the execution options and request to the pipeline.
"""

import collections.abc as cabc
import dataclasses as dc
import time
import typing as typ

from lading.commands import publish_metrics
from lading.commands.publish_digest_mode import DigestMode
from lading.commands.publish_errors import ExpectedDigestsError, PublishPreflightError

if typ.TYPE_CHECKING:
    import logging
    from pathlib import Path

    from lading.commands import (
        publish_archive_check,
        publish_outcomes,
        publish_plan,
        publish_sccache,
        publish_staging_types,
    )
    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_registry import PublishedDigestFetcher
    from lading.commands.publish_skip import SkipPreflightDecision
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.utils.secret_scope import SecretScope
    from lading.workspace import WorkspaceCrate, WorkspaceGraph


@dc.dataclass(frozen=True, slots=True)
class PublishOptions:
    """Runtime configuration for publish planning, staging, and checks.

    Attributes
    ----------
    allow_dirty : bool
        Whether preflight checks permit a workspace with uncommitted changes.
    live : bool
        Whether to invoke ``cargo publish`` without ``--dry-run``.
    build_directory : Path | None
        Optional parent directory for the staged workspace.
    preserve_symlinks : bool
        Whether staging copies symbolic links as links rather than targets.
    cleanup : bool
        Whether the staged workspace is removed when publication ends.
        Defaults to :data:`True`; a staged copy is the whole workspace plus
        its verify build, and leaving it behind filled a 1.9 TB volume
        (issue #269). Set it to :data:`False`, or pass ``--keep-staging``, to
        retain the copy for debugging; the path is then logged.
    configuration : LadingConfig | None
        Optional loaded configuration used instead of loading it from disk.
    workspace : WorkspaceGraph | None
        Optional graph used for the initial plan. Checked publication always
        performs fresh locked discovery after pre-flight.
    command_runner : CommandRunner | None
        Optional command runner, primarily for dependency injection and tests.
    allow_unpublished_workspace_deps : bool
        Whether dry-run index failures for planned workspace dependencies become
        warnings rather than preflight failures.
    sccache_stats : bool
        Whether to collect compiler-cache statistics for cargo invocations.
    sccache_stats_json : Path | None
        Optional JSON report destination for compiler-cache statistics.
    skip_preflight : SkipPreflightDecision | None
        Optional explicit decision, with its provenance, about skipping the
        preflight auxiliary builds and the cargo check/test pair. When
        ``None``, the ``[preflight] skip`` setting decides.
    summary_json : Path | None
        Optional JSON report for per-crate outcomes, relative to the workspace.
    expect_digests : Path | None
        Optional ``sha256sum``-format file of expected archive digests
        (``--expect-digests``). A relative path resolves against the workspace
        root. Lading checks the ``cargo package`` archive before upload and
        compares the archive from ``cargo publish`` afterwards. A mismatch
        in uploaded bytes is detected after upload. Cargo receives
        ``--locked`` and publication is limited to crates.io.
    cargo_environment : CargoEnvironment | None
        The Cargo environment resolved by the caller: ``CARGO_REGISTRY_DEFAULT``,
        Cargo's home directory, and the registry token values to hide from
        subprocess output. Required with ``expect_digests``, which refuses to
        run when it is missing rather than guess from less information;
        the digest checks use these caller-resolved settings.
    published_digest_fetcher : PublishedDigestFetcher | None
        Optional replacement for the crates.io archive download, so tests
        never reach the network. Only used with ``expect_digests``.
    scope : SecretScope | None
        Parent diagnostic scope for checked publication. It receives values
        learned by the command before the caller renders the outcome.
    require_tag : bool | None
        Optional explicit decision about verifying release provenance before a
        live publish. When ``None``, the ``publish.provenance.require_tag``
        setting decides. A dry run never applies the check.
    record_digests : Path | None
        Optional file to write the staged archives' digests to
        (``--record-digests``). A relative path resolves against the workspace
        root. The run stages and rewrites the workspace as any publish does,
        packages every publishable crate in one ``cargo package`` run and
        writes the file without calling ``cargo publish``. It excludes ``live``
        and ``expect_digests``, and needs ``cargo_environment``.
    """

    allow_dirty: bool = True
    live: bool = False
    build_directory: Path | None = None
    preserve_symlinks: bool = True
    cleanup: bool = True
    configuration: LadingConfig | None = None
    workspace: WorkspaceGraph | None = None
    command_runner: CommandRunner | None = None
    allow_unpublished_workspace_deps: bool = False
    sccache_stats: bool = False
    sccache_stats_json: Path | None = None
    skip_preflight: SkipPreflightDecision | None = None
    summary_json: Path | None = None
    expect_digests: Path | None = None
    cargo_environment: CargoEnvironment | None = None
    published_digest_fetcher: PublishedDigestFetcher | None = None
    scope: SecretScope | None = dc.field(default=None, repr=False)
    require_tag: bool | None = None
    record_digests: Path | None = None

    @property
    def digest_path(self) -> Path | None:
        """The digest file this run records or checks, if it does either.

        Either one fixes the lockfile and registry and hides registry tokens,
        so that the archives recorded and checked are built alike.
        """
        return self.record_digests or self.expect_digests


def _require_recording_options(options: PublishOptions) -> None:
    """Refuse recording alongside a publication or a digest check."""
    if options.record_digests is None:
        return
    conflict = "--live" if options.live else None
    if options.expect_digests is not None:
        conflict = DigestMode.CHECKING.flag
    if conflict is not None:
        message = f"{DigestMode.RECORDING.flag} cannot be combined with {conflict}"
        raise ExpectedDigestsError(message)


def validate_publication_options(
    options: PublishOptions, *, logger: logging.Logger
) -> None:
    """Raise for invalid publish option combinations."""
    if options.live and options.allow_unpublished_workspace_deps:
        message = (
            "Unpublished workspace dependency override is only valid in dry-run "
            "mode. Live publish requires all dependency packages to be "
            "available on crates.io before the dependent crate is published."
        )
        logger.error(message)
        raise PublishPreflightError(message)
    _require_recording_options(options)
    if options.digest_path is not None and options.cargo_environment is None:
        mode = DigestMode.RECORDING if options.record_digests else DigestMode.CHECKING
        message = (
            f"{mode.flag} needs the Cargo environment resolved by the "
            "caller: pass PublishOptions.cargo_environment (the command line "
            "does this). Lading does not read the ambient environment here, and "
            "guessing could miss an alternate default registry."
        )
        raise ExpectedDigestsError(message)
    if options.allow_unpublished_workspace_deps:
        logger.info(
            "Allowing unpublished workspace dependencies during dry-run publish"
        )


@dc.dataclass(frozen=True, slots=True)
class PublishExecutionOptions:
    """Runtime flags that affect cargo package/publish invocations.

    Attributes
    ----------
    environ : cabc.Mapping[str, str] | None
        Environment the ``cargo publish`` subprocess inherits, used to explain
        the effective ``CARGO_HOME`` in a missing-token hint. :data:`None`
        captures the process environment at the point the hint is built.
    """

    live: bool
    allow_dirty: bool
    allow_unpublished_workspace_deps: bool = False
    sccache_stats: bool = False
    sccache_stats_json: Path | None = None
    environ: cabc.Mapping[str, str] | None = dc.field(default=None, repr=False)
    locked: bool = False
    verifier: publish_archive_check.ArchiveVerifier | None = None
    archive_output: Path | None = None
    record_digests: Path | None = None
    redact: cabc.Callable[[str], str] = str
    measurements: publish_metrics.PublishMetrics | None = None

    @property
    def metric_sink(self) -> publish_metrics.PublishMetrics:
        """The run's metric sink, or an immediate one for direct callers."""
        return self.measurements or publish_metrics.PublishMetrics(redact=self.redact)


@dc.dataclass(frozen=True, slots=True)
class _DispatchRequest:
    """Inputs for one publication dispatch.

    Bundling them keeps the dispatcher's signature small and lets the
    run-owned outcome ledger travel with the execution handles it belongs to.
    """

    plan: publish_plan.PublishPlan
    preparation: publish_staging_types.PublishPreparation
    options: PublishExecutionOptions
    runner: CommandRunner
    ledger: publish_outcomes.PublishLedger | None = None


@dc.dataclass(frozen=True, slots=True)
class _PublicationPipelineState:
    """Shared immutable state for cargo package and publish invocations."""

    plan: publish_plan.PublishPlan
    preparation: publish_staging_types.PublishPreparation
    options: PublishExecutionOptions
    clock: cabc.Callable[[], float] = time.perf_counter
    sccache: publish_sccache.SccacheSession | None = None
    ledger: publish_outcomes.PublishLedger | None = None

    def position(self, crate: WorkspaceCrate) -> str:
        """Return the crate's ``n/total`` position in publish order."""
        return f"{self.plan.publishable.index(crate) + 1}/{len(self.plan.publishable)}"
