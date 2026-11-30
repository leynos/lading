"""The Git-evidence port the release-provenance policy depends on.

Keeping the port in its own module separates the domain contract from the
command-runner adapter that implements it, and keeps both modules within the
file-size ceiling. :mod:`lading.commands.publish_provenance_repository`
re-exports :class:`ReleaseProvenanceRepository` so existing imports keep
working.

Examples
--------
>>> from lading.commands.publish_provenance_port import ReleaseProvenanceRepository
>>> ReleaseProvenanceRepository.__name__
'ReleaseProvenanceRepository'
"""

import typing as typ

from lading.exceptions import LadingError


class ReleaseProvenanceRepository(typ.Protocol):
    """Port naming the Git evidence a release-provenance check requires."""

    def is_valid_tag_ref(self, tag: str) -> bool:
        """Return whether ``tag`` is a valid Git tag name.

        Parameters
        ----------
        tag : str
            Short tag name, without the ``refs/tags/`` prefix.

        Returns
        -------
        bool
            :data:`True` when Git accepts ``refs/tags/<tag>`` as a ref name.

        Raises
        ------
        GitOperationalError
            If the ref-name probe cannot run.
        """

    def find_local_tag(self, tag: str) -> str | None:
        """Return the full ref name of the local tag, or ``None``.

        Parameters
        ----------
        tag : str
            Short tag name, without the ``refs/tags/`` prefix.

        Returns
        -------
        str | None
            ``refs/tags/<tag>`` when that exact ref exists locally, otherwise
            :data:`None`. A longer tag that merely starts with ``tag`` is not a
            match.

        Raises
        ------
        GitOperationalError
            If the ref listing cannot run.
        """

    def resolve_commit(self, revision: str) -> str | None:
        """Return the commit OID ``revision`` peels to, or ``None``.

        Parameters
        ----------
        revision : str
            Revision expression such as ``HEAD`` or ``refs/tags/v1.0.0``.

        Returns
        -------
        str | None
            The commit object ID, or :data:`None` when ``revision`` does not
            resolve to a commit (for example a tag naming a blob).

        Raises
        ------
        GitOperationalError
            If Git reports a failure that is not a resolution miss.
        """

    def is_configured_remote(self, remote: str) -> bool:
        """Return whether ``remote`` names a remote configured in the repository.

        Parameters
        ----------
        remote : str
            Candidate remote name.

        Returns
        -------
        bool
            :data:`True` when the repository has a remote with exactly this
            name.

        Raises
        ------
        GitOperationalError
            If the remote listing cannot run.
        """

    def remote_tag_oid(self, remote: str, tag: str) -> str | None:
        """Return the commit OID ``tag`` names on ``remote``, or ``None``.

        Parameters
        ----------
        remote : str
            Configured Git remote name; never a URL.
        tag : str
            Short tag name, without the ``refs/tags/`` prefix.

        Returns
        -------
        str | None
            The peeled commit object ID when the remote has the tag, otherwise
            :data:`None` when the remote answered and does not have it.

        Raises
        ------
        GitOperationalError
            If the remote is unreachable, the probe exceeds its deadline, or it
            exits unsuccessfully for any reason other than matching nothing.
        """


class GitOperationalError(LadingError):
    """Raise when a Git command cannot produce provenance evidence.

    A missing ref is not this error: the port reports absence with ``None`` so
    the policy can distinguish "the release is not tagged" from "the probe could
    not run". This error is reserved for spawn failures, undecodable output,
    timeouts, and unexpected non-zero exit codes.
    """


__all__ = ["GitOperationalError", "ReleaseProvenanceRepository"]
