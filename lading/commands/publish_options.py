"""Configuration supplied by callers of the publish command."""

import dataclasses as dc
import typing as typ

from lading.commands.publish_errors import ExpectedDigestsError, PublishPreflightError

if typ.TYPE_CHECKING:
    import logging
    from pathlib import Path

    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_registry import PublishedDigestFetcher
    from lading.commands.publish_skip import SkipPreflightDecision
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.utils.secret_scope import SecretScope
    from lading.workspace import WorkspaceGraph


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
        Optional discovered workspace graph used instead of rediscovery.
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
    if options.expect_digests is not None and options.cargo_environment is None:
        message = (
            "--expect-digests needs the Cargo environment resolved by the "
            "caller: pass PublishOptions.cargo_environment (the command line "
            "does this). Lading does not read the ambient environment here, and "
            "guessing could miss an alternate default registry."
        )
        raise ExpectedDigestsError(message)
    if options.allow_unpublished_workspace_deps:
        logger.info(
            "Allowing unpublished workspace dependencies during dry-run publish"
        )
