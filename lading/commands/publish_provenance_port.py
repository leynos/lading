"""The ports the release-provenance policy depends on.

Two ports keep the policy free of infrastructure. :class:`ReleaseVersionSource`
supplies the release version the workspace declares, so the policy never reads
or parses a manifest itself. :class:`ReleaseProvenanceRepository` supplies the
Git evidence, and is shaped in the policy's own vocabulary — a head commit, a
tag's commit, a remote's tag — rather than mirroring ``git rev-parse`` or
``git for-each-ref``.

Keeping the ports in their own module separates those contracts from the
adapters that implement them, and keeps every module within the file-size
ceiling.

Examples
--------
>>> from lading.commands.publish_provenance_port import ReleaseProvenanceRepository
>>> ReleaseProvenanceRepository.__name__
'ReleaseProvenanceRepository'
"""

import typing as typ

from lading.exceptions import LadingError


class ReleaseVersionSource(typ.Protocol):
    """Port supplying the release version the workspace declares."""

    def declared_version(self) -> str:
        """Return the release version declared by the workspace.

        Returns
        -------
        str
            The declared version, unvalidated. The policy decides whether it
            is a semantic version, so a malformed value is refused there with
            the policy's own diagnostic.

        Raises
        ------
        PublishProvenanceError
            If the declaration cannot be read at all — the manifest is missing,
            unparseable, or declares no version.
        """


class ReleaseProvenanceRepository(typ.Protocol):
    """Port naming the Git evidence a release-provenance check requires.

    Every operation is phrased in the policy's terms. Git's own vocabulary —
    revision expressions, ``refs/tags/`` prefixes, ``HEAD`` — stays inside the
    adapter that implements this port.
    """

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

    def has_local_tag(self, tag: str) -> bool:
        """Return whether the repository carries exactly this tag.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        bool
            :data:`True` when a tag with exactly this name exists locally. A
            longer tag that merely starts with ``tag`` is not a match.

        Raises
        ------
        GitOperationalError
            If the tag listing cannot run.
        """

    def head_commit(self) -> str | None:
        """Return the commit ``HEAD`` names, or ``None``.

        Returns
        -------
        str | None
            The commit object ID, or :data:`None` when ``HEAD`` does not
            resolve to a commit.

        Raises
        ------
        GitOperationalError
            If Git reports a failure that is not a resolution miss.
        """

    def tag_commit(self, tag: str) -> str | None:
        """Return the commit the local tag names, or ``None``.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        str | None
            The peeled commit object ID, or :data:`None` when the tag does not
            name a commit.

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


__all__ = [
    "GitOperationalError",
    "ReleaseProvenanceRepository",
    "ReleaseVersionSource",
]
