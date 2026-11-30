"""Exception types shared by publish command workflows.

``publish_errors`` defines the public error boundary for publish orchestration.
Pre-flight components raise :class:`PublishPreflightError` when local checks
cannot prove the workspace is ready to publish. The live and dry-run publish
pipelines raise :class:`PublishError` when cargo publication work fails after
those checks have completed. The release-provenance check raises
:class:`PublishProvenanceError`, a pre-flight failure that a live publish can
resolve only by tagging and pushing the commit it publishes.

Both classes inherit from :class:`lading.exceptions.LadingError`, carry their
message through the standard exception ``args`` tuple, and avoid additional
mutable state. Callers of ``lading.commands.publish.run`` can catch
:class:`PublishPreflightError` to handle both validation and publish failures
through one path, or catch :class:`PublishError` first when publish-phase
failures need distinct handling.

Examples
--------
>>> from lading.commands.publish_errors import PublishError
>>> try:
...     raise PublishError("cargo publish failed")
... except PublishError as exc:
...     str(exc)
'cargo publish failed'
"""

from lading.exceptions import LadingError


class PublishPreflightError(LadingError):
    """Raise when required pre-publication checks fail.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`LadingError`; the first
        argument is conventionally the human-readable failure message.

    Attributes
    ----------
    args
        The message arguments stored by :class:`LadingError`.

    Notes
    -----
    Pre-flight helpers raise this exception before publication begins, for
    example when the working tree is dirty, an auxiliary build command fails,
    or a cargo check/test pre-flight command exits unsuccessfully.
    """


class PublishProvenanceError(PublishPreflightError):
    """Raise when a live publish cannot prove its release provenance.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`PublishPreflightError`; the first
        argument is conventionally the human-readable failure message naming
        the tag, the commit, and the remote that were verified.

    Attributes
    ----------
    args
        The message arguments stored by :class:`PublishPreflightError`.

    Notes
    -----
    The check runs before the publish pre-flight, so this failure aborts a live
    publish before any workspace is staged or any crate is packaged. It
    subclasses :class:`PublishPreflightError` so the publish command's existing
    failure path reports it without a dedicated handler.
    """


class PublishError(PublishPreflightError):
    """Raise when crate publishing fails after pre-flight checks.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`PublishPreflightError`; the first
        argument is conventionally the human-readable cargo failure message.

    Attributes
    ----------
    args
        The message arguments stored by :class:`PublishPreflightError`.

    Notes
    -----
    ``PublishError`` subclasses :class:`PublishPreflightError` so callers can
    handle all publish command failures through the broader pre-flight error
    boundary while still distinguishing failures from the cargo publish phase
    when needed.
    """


class PublishCredentialsError(PublishPreflightError):
    """Raise when a live publish cannot resolve registry credentials.

    Parameters
    ----------
    *args
        Positional arguments passed to :class:`PublishPreflightError`; the first
        argument is the message naming the registries, the checked credential
        sources, and the effective ``CARGO_HOME``.

    Attributes
    ----------
    args
        The message arguments stored by :class:`PublishPreflightError`.

    Notes
    -----
    The live publish command raises this before the pre-flight checks start, so
    a workspace that cannot authenticate never spends the pre-flight, staging,
    and packaging time only to fail on its first ``cargo publish``. Dry runs do
    not resolve credentials and never raise this error.

    Examples
    --------
    >>> from lading.commands.publish_errors import PublishCredentialsError
    >>> try:
    ...     raise PublishCredentialsError("no credentials for crates-io")
    ... except PublishPreflightError as exc:
    ...     str(exc)
    'no credentials for crates-io'
    """


class ExpectedDigestsError(PublishPreflightError):
    """Raise when the ``--expect-digests`` file cannot be used for this run.

    The file is unreadable, malformed, or disagrees with the publish plan.
    Lading raises it before it stages, packages, or uploads anything.
    """


class ArchiveMismatchError(PublishPreflightError):
    """Raise when a packaged archive differs from its expected digest.

    Raised after ``cargo package`` and before ``cargo publish`` for the crate,
    so nothing has been uploaded for it or for any later crate.
    """


class UploadedArchiveMismatchError(PublishError):
    """Raise when the archive ``cargo publish`` uploaded differs from expectation.

    The upload cannot be undone; the error exists so the run fails loudly.
    """


class PublishedArchiveConflictError(PublishError):
    """Raise when the archive already on the registry differs from expectation.

    The version is taken, so the only recovery is a new version.
    """


class PublishedArchiveUnavailableError(PublishError):
    """Raise when the published archive cannot be fetched or hashed.

    This is neither "not published" nor a mismatch: lading cannot tell whether
    the version is safe to skip, so it stops instead of guessing.
    """


class ArchiveUnavailableError(PublishError):
    """Raise when an archive that must be compared cannot be located or read."""


__all__ = [
    "ArchiveMismatchError",
    "ArchiveUnavailableError",
    "ExpectedDigestsError",
    "PublishCredentialsError",
    "PublishError",
    "PublishPreflightError",
    "PublishProvenanceError",
    "PublishedArchiveConflictError",
    "PublishedArchiveUnavailableError",
    "UploadedArchiveMismatchError",
]
