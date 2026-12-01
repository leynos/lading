"""The scripted release-provenance repository double.

``ProvenanceRepositoryDouble`` answers the ``ReleaseProvenanceRepository``
port from scripted state and journals every call, so a policy test can assert
both the verdict and the evidence the policy asked for. Builders that produce
a released-workspace default live here too; the workspace and configuration
builders live in :mod:`tests.unit.publish.provenance_workspace_doubles`.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ

RELEASE_TAG = "v0.1.0"
HEAD_OID = "1" * 40
OTHER_OID = "2" * 40

# The port's lookup methods answer strings or nothing; the journaling helper
# is generic over the answer and the key it is looked up by.
_Answer = typ.TypeVar("_Answer")
_Key = typ.TypeVar("_Key")

__all__ = [
    "HEAD_OID",
    "OTHER_OID",
    "RELEASE_TAG",
    "ProvenanceRepositoryDouble",
    "RepositoryOptions",
    "make_provenance_repository",
]


@dc.dataclass(slots=True)
class ProvenanceRepositoryDouble:
    """In-memory :class:`ReleaseProvenanceRepository` with scripted answers.

    Every method appends its arguments to :attr:`calls` before answering, so a
    test can assert the policy asked the port for the evidence it needed and
    not for anything else. A method named in :attr:`raise_for` raises the
    scripted exception instead of answering, which exercises the operational
    failure path without a subprocess.

    Attributes
    ----------
    valid_ref : bool
        Answer returned by ``is_valid_tag_ref``.
    local_tag_name : str | None
        Answer returned by ``find_local_tag``.
    commits : dict[str, str | None]
        Answers keyed by revision for ``resolve_commit``. An absent revision
        answers :data:`None`, matching a revision that does not resolve.
    remote : dict[tuple[str, str], str | None]
        Answers keyed by ``(remote, tag)`` for ``remote_tag_oid``. An absent
        key answers :data:`None`, matching a tag absent from the remote.
    configured_remotes : set[str]
        Names ``is_configured_remote`` accepts; defaults to ``{"origin"}``.
    raise_for : dict[str, Exception]
        Exceptions to raise, keyed by method name.
    calls : list[tuple[str, tuple[str, ...]]]
        Recorded ``(method, arguments)`` pairs.
    """

    valid_ref: bool = True
    local_tag_name: str | None = f"refs/tags/{RELEASE_TAG}"
    commits: dict[str, str | None] = dc.field(default_factory=dict)
    remote: dict[tuple[str, str], str | None] = dc.field(default_factory=dict)
    configured_remotes: set[str] = dc.field(default_factory=lambda: {"origin"})
    raise_for: dict[str, Exception] = dc.field(default_factory=dict)
    calls: list[tuple[str, tuple[str, ...]]] = dc.field(default_factory=list)

    def _record(self, method: str, *arguments: str) -> None:
        """Record the call, then raise any scripted failure for ``method``."""
        self.calls.append((method, arguments))
        failure = self.raise_for.get(method)
        if failure is not None:
            raise failure

    def _lookup(
        self,
        method: str,
        table: cabc.Mapping[_Key, _Answer],
        key: _Key,
        *arguments: str,
    ) -> _Answer | None:
        """Journal one lookup call and return its scripted answer, if any.

        Parameters
        ----------
        method : str
            Port method name, recorded in :attr:`calls`.
        table : cabc.Mapping[_Key, _Answer]
            Scripted answers keyed by the value being looked up.
        key : _Key
            Value to look up in ``table``.
        *arguments : str
            Arguments to record. ``key`` is a structure (a revision, or a
            remote and tag pair) while the journal keeps the call's own
            argument strings.

        Returns
        -------
        _Answer | None
            The scripted answer for ``key``, or :data:`None` when the table has
            no entry — matching a revision or remote tag that does not resolve.
        """
        self._record(method, *arguments)
        return table.get(key)

    def is_valid_tag_ref(self, tag: str) -> bool:
        """Return the scripted ref-validity answer.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        bool
            :attr:`valid_ref`, unchanged.
        """
        self._record("is_valid_tag_ref", tag)
        return self.valid_ref

    def has_local_tag(self, tag: str) -> bool:
        """Return the scripted local tag name.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        str | None
            :attr:`local_tag_name`, unchanged.
        """
        self._record("has_local_tag", tag)
        # Answer only when the scripted ref actually names the queried tag;
        # a double that answered regardless would hide a mismatched lookup.
        return self.local_tag_name == f"refs/tags/{tag}"

    def head_commit(self) -> str | None:
        """Return the scripted commit answer for ``HEAD``.

        Returns
        -------
        str | None
            The OID scripted under ``HEAD`` in :attr:`commits`, or
            :data:`None` when no entry is scripted.
        """
        self._record("head_commit")
        return self.commits.get("HEAD")

    def tag_commit(self, tag: str) -> str | None:
        """Return the scripted commit answer for the local ``tag``.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        str | None
            The OID scripted for ``refs/tags/<tag>``, or :data:`None`.
        """
        return self._lookup("tag_commit", self.commits, f"refs/tags/{tag}", tag)

    def is_configured_remote(self, remote: str) -> bool:
        """Return whether ``remote`` is in the scripted configured set.

        Parameters
        ----------
        remote : str
            Candidate remote name.

        Returns
        -------
        bool
            :data:`True` when ``remote`` is a member of
            :attr:`configured_remotes`.
        """
        self._record("is_configured_remote", remote)
        return remote in self.configured_remotes

    def remote_tag_oid(self, remote: str, tag: str) -> str | None:
        """Return the scripted remote answer for ``(remote, tag)``.

        Parameters
        ----------
        remote : str
            Remote name under test.
        tag : str
            Short tag name under test.

        Returns
        -------
        str | None
            The OID scripted in :attr:`remote` for the pair, or :data:`None`.
        """
        return self._lookup("remote_tag_oid", self.remote, (remote, tag), remote, tag)


class RepositoryOptions(typ.TypedDict, total=False):
    """Keyword overrides accepted by :func:`make_provenance_repository`.

    ``total=False`` because each field falls back to the released-workspace
    default; enumerating the keys keeps a mistyped override a type error rather
    than a silently ignored entry.
    """

    valid_ref: bool
    local_tag_name: str | None
    tag_oid: str | None
    head_oid: str | None
    remote_oid: str | None
    configured_remotes: set[str]


def make_provenance_repository(
    **overrides: typ.Unpack[RepositoryOptions],
) -> ProvenanceRepositoryDouble:
    """Return a double whose answers describe a released, pushed workspace.

    Every override falls back to a consistent happy path: a valid tag, a local
    tag ref, both revisions resolving to :data:`HEAD_OID`, that same commit on
    ``origin``, and ``origin`` configured.

    Parameters
    ----------
    **overrides : Unpack[RepositoryOptions]
        Answers to replace. ``set()`` for ``configured_remotes`` models a
        repository with no remotes.

    Returns
    -------
    ProvenanceRepositoryDouble
        A fresh double with the merged answers and an empty call journal.
    """
    return ProvenanceRepositoryDouble(
        valid_ref=overrides.get("valid_ref", True),
        local_tag_name=overrides.get("local_tag_name", f"refs/tags/{RELEASE_TAG}"),
        commits={
            f"refs/tags/{RELEASE_TAG}": overrides.get("tag_oid", HEAD_OID),
            "HEAD": overrides.get("head_oid", HEAD_OID),
        },
        remote={("origin", RELEASE_TAG): overrides.get("remote_oid", HEAD_OID)},
        configured_remotes=overrides.get("configured_remotes", {"origin"}),
    )
