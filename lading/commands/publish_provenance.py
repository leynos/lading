"""Release-provenance decision and policy for ``lading publish``.

``lading publish --live`` uploads crates that cannot be amended afterwards, so
the commit it publishes should be identifiable publicly. This module owns the
opt-in check that proves it:

* :func:`resolve_provenance` decides whether the check runs and which input
  asked for it, following the same precedence and provenance pattern as the
  pre-flight skip decision in :mod:`lading.commands.publish_skip`.
* :func:`verify_release_provenance` runs the initial proof — release version,
  local tag, and remote tag — before the publish pre-flight, and returns the
  :class:`VerifiedRelease` it proved.
* :func:`confirm_verified_head` re-checks, after the pre-flight, that ``HEAD``
  still names the verified commit, and :func:`verify_crate_versions` then runs
  the advisory crate-version comparison once the workspace graph is available.

The individual checks and their metric accounting live in
:mod:`lading.commands.publish_provenance_checks`.

The check is live-only. A dry run publishes nothing, so an enabled check is
reported as not applicable by the caller and records no metric.

What this check proves is narrow, and the users' guide says so: the tag names
the commit at ``HEAD`` and the remote carries that tag. It cannot prove that
the staged tree equals the tagged tree, because packaging copies the working
tree; that is what ``--forbid-dirty`` is for.

Examples
--------
>>> resolve_provenance(override=None, configured=False).enabled
False
>>> resolve_provenance(override=True, configured=False).description
'the --require-tag command-line flag'
"""

import dataclasses as dc
import enum
import logging
import typing as typ

from lading.commands import publish_provenance_checks as checks
from lading.commands.publish_errors import PublishProvenanceError
from lading.commands.publish_provenance_checks import (
    CHECK_CRATE_VERSIONS as CHECK_CRATE_VERSIONS,
)
from lading.commands.publish_provenance_checks import (
    CHECK_HEAD_STABLE as CHECK_HEAD_STABLE,
)
from lading.commands.publish_provenance_checks import (
    CHECK_LOCAL_TAG as CHECK_LOCAL_TAG,
)
from lading.commands.publish_provenance_checks import (
    CHECK_RELEASE_VERSION as CHECK_RELEASE_VERSION,
)
from lading.commands.publish_provenance_checks import (
    CHECK_REMOTE_TAG as CHECK_REMOTE_TAG,
)
from lading.commands.publish_provenance_checks import (
    OUTCOME_ERROR as OUTCOME_ERROR,
)
from lading.commands.publish_provenance_checks import (
    OUTCOME_FAILED as OUTCOME_FAILED,
)
from lading.commands.publish_provenance_checks import (
    OUTCOME_PASSED as OUTCOME_PASSED,
)
from lading.commands.publish_provenance_checks import (
    OUTCOME_WARNING as OUTCOME_WARNING,
)
from lading.commands.publish_provenance_checks import (
    PROVENANCE_METRIC as PROVENANCE_METRIC,
)
from lading.commands.publish_provenance_port import (
    GitOperationalError,
    ReleaseProvenanceRepository,
    ReleaseVersionSource,
)

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.config import LadingConfig
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)


class ProvenanceSource(enum.StrEnum):
    """The input that supplied a release-provenance decision.

    The member values are metric label values; the decision carries the
    human-readable phrase the publish log prints.
    """

    CONFIGURATION = "configuration"
    COMMAND_LINE = "command-line"


_SOURCE_DESCRIPTIONS: dict[ProvenanceSource, str] = {
    ProvenanceSource.CONFIGURATION: (
        "the lading.toml [publish.provenance] require_tag setting"
    ),
    ProvenanceSource.COMMAND_LINE: "the --require-tag command-line flag",
}


@dc.dataclass(frozen=True, slots=True)
class ProvenanceDecision:
    """A release-provenance decision together with the input that supplied it.

    Parameters
    ----------
    enabled : bool
        Whether the check was requested.
    source : ProvenanceSource
        The input that supplied ``enabled``.

    Examples
    --------
    >>> decision = ProvenanceDecision(
    ...     enabled=True, source=ProvenanceSource.COMMAND_LINE
    ... )
    >>> decision.applies_to(live=True)
    True
    >>> decision.applies_to(live=False)
    False
    >>> decision.description
    'the --require-tag command-line flag'
    """

    enabled: bool
    source: ProvenanceSource

    def applies_to(self, *, live: bool) -> bool:
        """Return whether the check runs for a publish of this mode.

        Parameters
        ----------
        live : bool
            Whether the publish is live rather than a dry run.

        Returns
        -------
        bool
            :data:`True` only when the check was requested and the publish is
            live.
        """
        return self.enabled and live

    @property
    def description(self) -> str:
        """The phrase naming the deciding input in operator-facing output."""
        return _SOURCE_DESCRIPTIONS[self.source]


def resolve_provenance(
    *, override: bool | None, configured: bool
) -> ProvenanceDecision:
    """Resolve an explicit override against the configured default.

    Parameters
    ----------
    override : bool | None
        The value the caller supplied, or :data:`None` when the caller
        expressed no preference. Keyword-only because a bare boolean at a call
        site cannot say which way it decides.
    configured : bool
        The ``publish.provenance.require_tag`` value from the active
        configuration.

    Returns
    -------
    ProvenanceDecision
        ``override`` labelled :attr:`ProvenanceSource.COMMAND_LINE` when one
        was supplied, otherwise ``configured`` labelled
        :attr:`ProvenanceSource.CONFIGURATION`.

    Examples
    --------
    >>> resolve_provenance(override=None, configured=True).enabled
    True
    >>> resolve_provenance(override=None, configured=True).source.value
    'configuration'
    >>> resolve_provenance(override=False, configured=True).enabled
    False
    """
    if override is not None:
        return ProvenanceDecision(
            enabled=override, source=ProvenanceSource.COMMAND_LINE
        )
    return ProvenanceDecision(enabled=configured, source=ProvenanceSource.CONFIGURATION)


def _raise_operational_failure(exc: GitOperationalError) -> typ.NoReturn:
    """Log and raise the provenance failure for a Git operational error."""
    message = f"Release provenance check could not complete: {exc}"
    raise PublishProvenanceError(message) from exc


@dc.dataclass(frozen=True, slots=True)
class VerifiedRelease:
    """The release version and commit a successful verification proved.

    Attributes
    ----------
    version : str
        Version declared by the workspace root manifest.
    tag : str
        Release tag rendered from the configured pattern.
    head_oid : str
        Commit the tag named at ``HEAD`` when the check ran.
    """

    version: str
    tag: str
    head_oid: str


def verify_release_provenance(
    workspace_root: Path,
    configuration: LadingConfig,
    *,
    version_source: ReleaseVersionSource,
    repository: ReleaseProvenanceRepository,
) -> VerifiedRelease:
    """Prove that the live publish target is a released, pushed commit.

    Parameters
    ----------
    workspace_root : Path
        Root directory whose path the operator-facing messages name.
    configuration : LadingConfig
        Active configuration supplying ``publish.provenance`` and
        ``publish.exclude``.
    version_source : ReleaseVersionSource
        Port supplying the version the workspace declares; bound to a manifest
        adapter by the caller.
    repository : ReleaseProvenanceRepository
        Port supplying the Git evidence; bound to a command runner by the
        caller.

    Returns
    -------
    VerifiedRelease
        The release version, its tag, and the commit the tag named at ``HEAD``.
        No workspace graph is read, so this can run before the pre-flight
        without invoking ``cargo metadata`` (which could rewrite a stale
        ``Cargo.lock`` before its freshness is checked).

    Raises
    ------
    PublishProvenanceError
        If the release version cannot be determined, the tag is invalid,
        missing, not a commit, or not at ``HEAD``, or the tag is missing from
        or names a different commit on the remote.

    Examples
    --------
    >>> from pathlib import Path
    >>> verify_release_provenance(  # doctest: +SKIP
    ...     Path("."), configuration, repository=repository
    ... )
    """  # ruff: ignore[docstring-extraneous-exception] - raised through a helper pydoclint cannot trace
    provenance = configuration.publish.provenance
    try:
        version, tag = checks.check_release_version(
            version_source, provenance.tag_pattern
        )
        head_oid, tag_oid = checks.check_local_tag(tag, workspace_root, repository)
        checks.check_remote_tag(tag, tag_oid, provenance.remote, repository)
    except GitOperationalError as exc:
        _raise_operational_failure(exc)
    LOGGER.info(
        "Release provenance verified: version %s, tag '%s' at %s, remote '%s'",
        version,
        tag,
        head_oid,
        provenance.remote,
    )
    return VerifiedRelease(version=version, tag=tag, head_oid=head_oid)


def verify_crate_versions(
    workspace: WorkspaceGraph, configuration: LadingConfig, version: str
) -> None:
    """Report publishable crates whose version is not the release version.

    This is advisory: a mismatch is logged and recorded as a ``warning``
    outcome, and the publish continues. It runs after the pre-flight because it
    needs the workspace graph, which is discovered only once the lockfile
    freshness guard has passed.

    Parameters
    ----------
    workspace : WorkspaceGraph
        The discovered workspace graph.
    configuration : LadingConfig
        Active configuration supplying ``publish.exclude``.
    version : str
        Release version to compare against.
    """
    mismatched = checks.check_crate_versions(workspace, configuration, version)
    if mismatched:
        LOGGER.info(
            "Release provenance: %d publishable crate(s) do not carry version %s",
            len(mismatched),
            version,
        )


def confirm_verified_head(
    repository: ReleaseProvenanceRepository, verified_head_oid: str
) -> None:
    """Refuse the publish when ``HEAD`` no longer names the verified commit.

    This is a precondition check on ``HEAD``, run immediately before staging:
    it proves which commit is checked out at that moment, not which tree is
    staged. Staging copies the working tree, so uncommitted changes can still
    differ from the tagged commit — that is what ``--forbid-dirty`` is for. The
    check closes the case the pre-flight can cause, where an auxiliary build
    command checks out a different commit before the copy is made.

    Parameters
    ----------
    repository : ReleaseProvenanceRepository
        The same port the verification used.
    verified_head_oid : str
        Commit OID :func:`verify_release_provenance` returned.

    Raises
    ------
    PublishProvenanceError
        If ``HEAD`` cannot be resolved or no longer names the verified commit.
    """  # ruff: ignore[docstring-extraneous-exception] - raised through a helper pydoclint cannot trace
    try:
        _confirm_head(repository, verified_head_oid)
    except GitOperationalError as exc:
        _raise_operational_failure(exc)


def _confirm_head(
    repository: ReleaseProvenanceRepository, verified_head_oid: str
) -> None:
    """Record the head-stability check, refusing a moved or unknown HEAD."""
    with checks.recorded_check(checks.CHECK_HEAD_STABLE):
        current = repository.head_commit()
        if current != verified_head_oid:
            message = (
                "Release provenance check failed: HEAD moved to "
                f"{current or 'an unresolvable commit'} during the pre-flight, "
                f"but the release tag was verified at {verified_head_oid}. "
                "Re-run the publish from the tagged commit."
            )
            raise PublishProvenanceError(message)
        LOGGER.info(
            "Release provenance: HEAD is still %s after the pre-flight",
            verified_head_oid,
        )


__all__ = [
    "CHECK_CRATE_VERSIONS",
    "CHECK_HEAD_STABLE",
    "CHECK_LOCAL_TAG",
    "CHECK_RELEASE_VERSION",
    "CHECK_REMOTE_TAG",
    "OUTCOME_ERROR",
    "OUTCOME_FAILED",
    "OUTCOME_PASSED",
    "OUTCOME_WARNING",
    "PROVENANCE_METRIC",
    "ProvenanceDecision",
    "ProvenanceSource",
    "VerifiedRelease",
    "confirm_verified_head",
    "resolve_provenance",
    "verify_crate_versions",
    "verify_release_provenance",
]
