"""Hold a live publish to its release provenance.

``publish`` runs :func:`verify_provenance` before the pre-flight,
:func:`verify_crate_versions` once the graph is loaded after it, and
:func:`confirm_verified_head` just before staging copies the tree. The rules
themselves live in ``publish_provenance``.
"""

import dataclasses as dc
import logging
import typing as typ

from lading.commands import publish_provenance
from lading.commands.publish_provenance_manifest import (
    CargoManifestVersionSource,
)
from lading.commands.publish_provenance_repository import (
    CargoReleaseProvenanceRepository,
)

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading import config as config_module
    from lading.commands.publish_options import PublishOptions
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceGraph

# The messages belong to the publish workflow, so they keep its logger.
LOGGER = logging.getLogger("lading.commands.publish")


@dc.dataclass(frozen=True, slots=True)
class ProvenanceRequest:
    """Bundle the release-provenance inputs this publish run was configured with.

    Attributes
    ----------
    options : PublishOptions
        The options of this publish run.
    configuration : config_module.LadingConfig
        The loaded lading configuration.
    runner : CommandRunner | None
        The injected command runner, or ``None`` for the subprocess runner.
    workspace : WorkspaceGraph | None
        The graph the caller supplied, if any.
    """

    options: PublishOptions
    configuration: config_module.LadingConfig
    runner: CommandRunner | None
    workspace: WorkspaceGraph | None


@dc.dataclass(frozen=True, slots=True)
class ProvenanceEvidence:
    """What a successful release-provenance check proved for this run.

    Attributes
    ----------
    release : publish_provenance.VerifiedRelease
        The version and commit the release was verified at.
    repository : CargoReleaseProvenanceRepository
        The repository port the check used, kept for the later ``HEAD`` check.
    """

    release: publish_provenance.VerifiedRelease
    repository: CargoReleaseProvenanceRepository


def _provenance_runner(request: ProvenanceRequest) -> CommandRunner:
    """Return the runner the provenance adapter owns.

    The adapter translates a failed Git probe into
    :class:`GitOperationalError` so the provenance stage can report it with its
    own diagnostic. The publish pipeline's ``invoke`` maps timeouts and drain
    failures onto :class:`PublishPreflightError` first, which would hide that
    boundary, so an injected runner is used as-is and the production runner is
    bound here rather than borrowed from the pipeline.

    Returns
    -------
    CommandRunner
        The injected runner, or the production subprocess runner.
    """
    if request.runner is not None:
        return request.runner
    from lading.runtime import subprocess_runner

    return subprocess_runner


def verify_provenance(
    workspace_root: Path, request: ProvenanceRequest
) -> ProvenanceEvidence | None:
    """Verify release provenance when enabled, without reading the workspace.

    No workspace graph is loaded here. ``cargo metadata`` can rewrite a stale
    ``Cargo.lock``, so loading before the pre-flight would weaken the lockfile
    freshness guard; the advisory crate-version check therefore runs once the
    graph is loaded after the pre-flight. The tag checks are independent of
    ``--skip-preflight``: skipping the compilation-heavy pre-flight must not
    disable a publication-correctness guard.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the Cargo workspace being published.
    request : ProvenanceRequest
        The options, configuration, runner and optional graph supplied to this
        publish run.

    Returns
    -------
    ProvenanceEvidence | None
        The verified release and the port when the live check ran, or
        :data:`None` when it was disabled or not applicable.
    """
    options = request.options
    decision = publish_provenance.resolve_provenance(
        override=options.require_tag,
        configured=request.configuration.publish.provenance.require_tag,
    )
    if not decision.enabled:
        return None
    if not options.live:
        LOGGER.info(
            "Release provenance: %s enabled the check, but a dry run publishes "
            "nothing, so it was not run.",
            decision.description,
        )
        return None
    repository = CargoReleaseProvenanceRepository(
        runner=_provenance_runner(request), workspace_root=workspace_root
    )
    release = publish_provenance.verify_release_provenance(
        workspace_root,
        request.configuration,
        version_source=CargoManifestVersionSource(workspace_root),
        repository=repository,
    )
    return ProvenanceEvidence(release=release, repository=repository)


def verify_crate_versions(
    evidence: ProvenanceEvidence | None,
    workspace: WorkspaceGraph,
    configuration: config_module.LadingConfig,
) -> None:
    """Run the advisory crate-version check when provenance ran.

    Parameters
    ----------
    evidence : ProvenanceEvidence | None
        The result of :func:`verify_provenance`; ``None`` skips the check.
    workspace : WorkspaceGraph
        The graph whose crate versions are compared with the release version.
    configuration : config_module.LadingConfig
        The loaded lading configuration.
    """
    if evidence is None:
        return
    publish_provenance.verify_crate_versions(
        workspace, configuration, evidence.release.version
    )


def confirm_verified_head(evidence: ProvenanceEvidence | None) -> None:
    """Refuse a moved ``HEAD`` immediately before staging copies the tree.

    Parameters
    ----------
    evidence : ProvenanceEvidence | None
        The result of :func:`verify_provenance`; ``None`` skips the check.
    """
    if evidence is None:
        return
    publish_provenance.confirm_verified_head(
        evidence.repository, evidence.release.head_oid
    )
