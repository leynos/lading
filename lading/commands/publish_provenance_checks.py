"""The individual release-provenance checks and their metric accounting.

Each check is one step of the proof :func:`lading.commands.publish_provenance
.verify_release_provenance` runs, and each records exactly one
``publish.provenance.check`` counter for the attempt — including an attempt
that raises — so an operator can see which step refused a release. The checks
depend only on the :class:`~lading.commands.publish_provenance_repository
.ReleaseProvenanceRepository` port, so none of them holds a command runner.

Examples
--------
>>> from lading.commands.publish_provenance_checks import PROVENANCE_METRIC
>>> PROVENANCE_METRIC
'publish.provenance.check'
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import logging
import typing as typ

from lading.commands import publish_plan
from lading.commands.publish_errors import PublishProvenanceError
from lading.commands.publish_provenance_version import (
    render_release_tag,
    validate_release_version,
)
from lading.utils import metrics

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_provenance_port import (
        ReleaseProvenanceRepository,
        ReleaseVersionSource,
    )
    from lading.config import LadingConfig
    from lading.workspace import WorkspaceCrate, WorkspaceGraph

LOGGER = logging.getLogger(__name__)

PROVENANCE_METRIC = "publish.provenance.check"

CHECK_RELEASE_VERSION = "release_version"
CHECK_LOCAL_TAG = "local_tag"
CHECK_REMOTE_TAG = "remote_tag"
CHECK_CRATE_VERSIONS = "crate_versions"
CHECK_HEAD_STABLE = "head_stable"

OUTCOME_PASSED = "passed"
OUTCOME_FAILED = "failed"
OUTCOME_WARNING = "warning"
OUTCOME_ERROR = "error"


@dc.dataclass(slots=True)
class CheckOutcome:
    """The outcome recorded for one started provenance check.

    The value starts as ``error`` so a check interrupted before it reaches a
    verdict, including by ``KeyboardInterrupt``, is not counted as a pass.
    """

    value: str = OUTCOME_ERROR


@contextlib.contextmanager
def recorded_check(check: str) -> cabc.Generator[CheckOutcome]:
    """Record one metric for a started check, defaulting to ``passed``.

    The counter is written in a ``finally`` block so a check that raises is
    still counted: ``failed`` for a refused release, ``error`` for anything
    that stopped the check from reaching a verdict.

    Parameters
    ----------
    check : str
        Value for the metric's ``check`` label; one of the ``CHECK_*``
        constants.

    Yields
    ------
    CheckOutcome
        Mutable outcome for the body, which may set ``warning`` for a
        non-fatal finding. The default is ``passed``.

    Notes
    -----
    Whatever the wrapped body raises is re-raised unchanged once the counter is
    written.
    """  # ruff: ignore[undocumented-raised-exception] - raised through a helper pydoclint cannot trace
    outcome = CheckOutcome()
    try:
        yield outcome
    except PublishProvenanceError:
        outcome.value = OUTCOME_FAILED
        raise
    except Exception:
        outcome.value = OUTCOME_ERROR
        raise
    else:
        if outcome.value == OUTCOME_ERROR:
            outcome.value = OUTCOME_PASSED
    finally:
        metrics.increment_counter(PROVENANCE_METRIC, check=check, outcome=outcome.value)


def check_release_version(
    version_source: ReleaseVersionSource, tag_pattern: str
) -> tuple[str, str]:
    """Return the release version and the tag rendered for it.

    Parameters
    ----------
    version_source : ReleaseVersionSource
        Port supplying the version the workspace declares.
    tag_pattern : str
        Template containing one ``{version}`` placeholder.

    Returns
    -------
    tuple[str, str]
        The declared version and the rendered tag.

    Raises
    ------
    PublishProvenanceError
        If the manifest cannot be read or parsed, declares no usable semantic
        version, or the pattern cannot render a tag.
    """  # ruff: ignore[extraneous-docstring-exception] - raised by the helpers it calls
    with recorded_check(CHECK_RELEASE_VERSION):
        version = validate_release_version(version_source.declared_version())
        tag = render_release_tag(tag_pattern, version)
        LOGGER.info(
            "Release provenance: version %s renders release tag '%s'", version, tag
        )
        return version, tag


def _require_tag_name(tag: str, repository: ReleaseProvenanceRepository) -> None:
    """Reject a tag name Git would not accept as a tag ref."""
    if repository.is_valid_tag_ref(tag):
        return
    message = (
        f"Release provenance check failed: '{tag}' is not a valid Git "
        "tag name. Check publish.provenance.tag_pattern."
    )
    raise PublishProvenanceError(message)


def _require_local_tag(
    tag: str, workspace_root: Path, repository: ReleaseProvenanceRepository
) -> None:
    """Reject a release tag the workspace does not carry."""
    if repository.has_local_tag(tag):
        return
    message = (
        f"Release provenance check failed: the release tag '{tag}' does "
        f"not exist in {workspace_root}. Tag the commit to publish as "
        f"'{tag}' before running a live publish."
    )
    raise PublishProvenanceError(message)


def _required_commit(oid: str | None, missing_message: str) -> str:
    """Return ``oid``, or raise ``missing_message`` when it is absent.

    Returns
    -------
    str
        The commit object ID the port answered with.

    Raises
    ------
    PublishProvenanceError
        If the port answered with :data:`None`.
    """
    if oid is None:
        raise PublishProvenanceError(missing_message)
    return oid


def _resolve_tagged_commit(tag: str, repository: ReleaseProvenanceRepository) -> str:
    """Return the commit the local release tag names."""
    return _required_commit(
        repository.tag_commit(tag),
        f"Release provenance check failed: the release tag '{tag}' does "
        "not resolve to a commit.",
    )


def _resolve_head_commit(
    workspace_root: Path, repository: ReleaseProvenanceRepository
) -> str:
    """Return the commit ``HEAD`` names."""
    return _required_commit(
        repository.head_commit(),
        f"Release provenance check failed: could not resolve HEAD to a "
        f"commit in {workspace_root}.",
    )


def _require_tag_at_head(tag: str, head_oid: str, tag_oid: str) -> None:
    """Reject a release tag that names any commit but ``HEAD``."""
    if head_oid == tag_oid:
        return
    message = (
        f"Release provenance check failed: the release tag '{tag}' "
        f"points at {tag_oid}, but HEAD is {head_oid}. Check out the "
        "tagged commit, or move the tag to the commit being published."
    )
    raise PublishProvenanceError(message)


def check_local_tag(
    tag: str,
    workspace_root: Path,
    repository: ReleaseProvenanceRepository,
) -> tuple[str, str]:
    """Return the ``HEAD`` and tag commit OIDs, requiring them to match.

    Parameters
    ----------
    tag : str
        Rendered release tag.
    workspace_root : Path
        Workspace the messages name.
    repository : ReleaseProvenanceRepository
        Port supplying the local Git evidence.

    Returns
    -------
    tuple[str, str]
        The commit ``HEAD`` names and the commit the tag names; equal by the
        time the check returns.

    Raises
    ------
    PublishProvenanceError
        If the tag name is invalid, the tag is missing or not a commit, `HEAD`
        does not resolve, or the two commits differ.
    GitOperationalError
        If a local Git lookup fails operationally.
    """  # ruff: ignore[extraneous-docstring-exception] - raised by the port it calls
    with recorded_check(CHECK_LOCAL_TAG):
        _require_tag_name(tag, repository)
        _require_local_tag(tag, workspace_root, repository)
        tag_oid = _resolve_tagged_commit(tag, repository)
        head_oid = _resolve_head_commit(workspace_root, repository)
        _require_tag_at_head(tag, head_oid, tag_oid)
        LOGGER.info(
            "Release provenance: release tag '%s' points at HEAD (%s) in %s",
            tag,
            head_oid,
            workspace_root,
        )
        return head_oid, tag_oid


def check_remote_tag(
    tag: str,
    tag_oid: str,
    remote: str,
    repository: ReleaseProvenanceRepository,
) -> str:
    """Return the remote commit OID, requiring the tag to name the local commit.

    Parameters
    ----------
    tag : str
        Rendered release tag.
    tag_oid : str
        Commit the local tag names.
    remote : str
        Configured remote name the probe addresses.
    repository : ReleaseProvenanceRepository
        Port supplying the remote evidence.

    Returns
    -------
    str
        The commit the tag names on the remote.

    Raises
    ------
    PublishProvenanceError
        If the remote is not configured, does not carry the tag, or carries it
        at a different commit.
    GitOperationalError
        If the probe itself fails.
    """  # ruff: ignore[extraneous-docstring-exception] - raised by the port it calls
    with recorded_check(CHECK_REMOTE_TAG):
        if not repository.is_configured_remote(remote):
            message = (
                f"Release provenance check failed: '{remote}' is not a remote "
                "configured in the repository, so the release tag cannot be "
                "proved to be published. Check publish.provenance.remote."
            )
            raise PublishProvenanceError(message)
        remote_oid = repository.remote_tag_oid(remote, tag)
        if remote_oid is None:
            message = (
                f"Release provenance check failed: the release tag '{tag}' was "
                f"not found on remote '{remote}'. Push the tag before running a "
                "live publish."
            )
            raise PublishProvenanceError(message)
        if remote_oid != tag_oid:
            message = (
                f"Release provenance check failed: the release tag '{tag}' "
                f"names commit {remote_oid} on remote '{remote}', but {tag_oid} "
                "locally. Push the tag after moving it."
            )
            raise PublishProvenanceError(message)
        LOGGER.info(
            "Release provenance: remote '%s' has release tag '%s' at %s",
            remote,
            tag,
            remote_oid,
        )
        return remote_oid


def check_crate_versions(
    workspace: WorkspaceGraph, configuration: LadingConfig, version: str
) -> tuple[tuple[str, str], ...]:
    """Return the publishable crates whose version is not the release version.

    This check is advisory: it never refuses a release.

    Parameters
    ----------
    workspace : WorkspaceGraph
        Discovered workspace graph.
    configuration : LadingConfig
        Active configuration supplying ``publish.exclude``.
    version : str
        Release version to compare against.

    Returns
    -------
    tuple[tuple[str, str], ...]
        ``(name, version)`` pairs for publishable crates off the release
        version; empty when every crate matches.
    """
    with recorded_check(CHECK_CRATE_VERSIONS) as outcome:
        crates = publish_plan.select_publishable_crates(
            workspace.crates, configuration.publish.exclude
        )
        mismatched = _mismatched_versions(crates, version)
        for name, crate_version in mismatched:
            LOGGER.warning(
                "Release provenance: crate '%s' carries version %s, not the "
                "release version %s",
                name,
                crate_version,
                version,
            )
        if not mismatched:
            LOGGER.info(
                "Release provenance: all %d publishable crate(s) carry version %s",
                len(crates),
                version,
            )
            return ()
        LOGGER.warning(
            "Release provenance: %d of %d publishable crate(s) do not carry the "
            "release version %s",
            len(mismatched),
            len(crates),
            version,
        )
        # Committed last: an interruption during the summary log stays `error`.
        outcome.value = OUTCOME_WARNING
        return mismatched


def _mismatched_versions(
    crates: cabc.Sequence[WorkspaceCrate], version: str
) -> tuple[tuple[str, str], ...]:
    """Return ``(name, version)`` pairs for crates off the release version."""
    return tuple(
        (crate.name, crate.version) for crate in crates if crate.version != version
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
    "CheckOutcome",
    "check_crate_versions",
    "check_local_tag",
    "check_release_version",
    "check_remote_tag",
    "recorded_check",
]
