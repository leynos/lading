"""Fetch the SHA-256 of an archive already published on crates.io.

``lading publish --expect-digests`` must tell a rerun of an interrupted
release (the version is on crates.io with the bytes the caller expects) from a
different upload of the same version. Cargo cannot say which: it only reports
that the version exists. This module downloads the published archive from the
crates.io static archive host and returns its digest.

The download is the only network access lading itself makes during a publish,
so it is a narrow, injectable port: :data:`PublishedDigestFetcher` takes a
crate name and version and returns a digest or :data:`None`. Production code
uses :func:`fetch_crates_io_digest`; tests pass a fake and never touch the
network. The archive is hashed as it streams in and is never held whole, and
the read is bounded, so a hostile or broken response cannot exhaust memory.

No credential is involved: the archive host is public, and the request carries
nothing but a generic ``User-Agent``.

Examples
--------
>>> crates_io_archive_url("alpha", "0.1.0")
'https://static.crates.io/crates/alpha/alpha-0.1.0.crate'
"""

import collections.abc as cabc
import http.client
import typing as typ

from lading.commands.publish_errors import (
    PublishedArchiveUnavailableError as PublishedArchiveUnavailableError,
)
from lading.commands.publish_registry_reads import Deadline
from lading.commands.publish_registry_retry import ATTEMPTS, retry_delay
from lading.commands.publish_registry_transport import FetchTransport as FetchTransport
from lading.commands.publish_registry_transport import fetch_once
from lading.commands.publish_registry_url import (
    crates_io_archive_url as crates_io_archive_url,
)

if typ.TYPE_CHECKING:
    from lading.commands.publish_registry_telemetry import FetchTelemetry

# Connecting, reads, waits and closing all spend from one lookup budget.
_TOTAL_BUDGET_SECONDS = 180.0

#: Construct the optional observer for one lookup.
type TelemetryFactory = cabc.Callable[
    [str, cabc.Callable[[], float], int], FetchTelemetry
]


class PublishedDigestFetcher(typ.Protocol):
    """Port that reports the digest of a crate version's published archive."""

    def __call__(self, name: str, version: str) -> str | None:
        """Return the published archive's SHA-256, or ``None`` if not published.

        Raises
        ------
        PublishedArchiveUnavailableError
            If the archive cannot be fetched or hashed, so whether the version
            is published is unknown. A fetcher never reports that as ``None``.
        """


def _unavailable(
    url: str, error: BaseException | None
) -> PublishedArchiveUnavailableError:
    """Return the error for a fetch that gave up."""
    return PublishedArchiveUnavailableError(
        f"Could not fetch the published archive {url}: {error}"
    )


def fetch_crates_io_digest(
    name: str,
    version: str,
    *,
    transport: FetchTransport | None = None,
    observe: TelemetryFactory | None = None,
) -> str | None:
    """Return the SHA-256 of ``name`` ``version`` as published on crates.io.

    Transient failures (HTTP 429 and 5xx, and network errors) are retried a
    few times. A 404 means the version is not published and returns ``None``.

    Parameters
    ----------
    name : str
        The crate's package name.
    version : str
        The crate's version.
    transport : FetchTransport | None
        Test seam for the network and the retry delay; production leaves it
        unset.
    observe : TelemetryFactory | None
        Builds the observer for this lookup. With no observer, the adapter
        performs network I/O without emitting telemetry.

    Returns
    -------
    str | None
        The lowercase hex digest of the published archive, or ``None`` when
        crates.io has no such version.

    Raises
    ------
    PublishedArchiveUnavailableError
        If the archive cannot be fetched after retrying, the response is too
        large, or the crate name or version is not valid.
    """
    url = crates_io_archive_url(name, version)
    active = FetchTransport() if transport is None else transport
    deadline = Deadline(
        active.clock, active.clock() + _TOTAL_BUDGET_SECONDS, _TOTAL_BUDGET_SECONDS
    )
    telemetry = None if observe is None else observe(url, active.clock, ATTEMPTS)
    try:
        digest = _fetch_with_retries(url, active, deadline, telemetry)
    except PublishedArchiveUnavailableError as error:
        if telemetry is not None:
            telemetry.gave_up(error.__cause__)
        raise
    if telemetry is not None:
        telemetry.finished(is_published=digest is not None)
    return digest


def _fetch_with_retries(
    url: str,
    transport: FetchTransport,
    deadline: Deadline,
    telemetry: FetchTelemetry | None,
) -> str | None:
    """Make attempts until one settles the lookup or retrying is spent.

    Returns
    -------
    str | None
        The digest, or ``None`` for a version crates.io does not have.

    Raises
    ------
    PublishedArchiveUnavailableError
        If a failure is permanent, or the attempts or the budget run out.
    """  # ruff: ignore[undocumented-raised-exception, extraneous-docstring-exception]  # raised through _unavailable
    failure: BaseException | None = None
    for attempt in range(1, ATTEMPTS + 1):
        if telemetry is not None:
            telemetry.attempt_started()
        try:
            return fetch_once(url, transport, deadline)
        except (OSError, http.client.HTTPException) as error:
            failure = error
            remaining = deadline.remaining()
            delay = retry_delay(error, attempt=attempt, remaining=remaining)
            if delay is None:
                break
            if telemetry is not None:
                telemetry.retrying(error, remaining)
            transport.sleep(delay)
    raise _unavailable(url, failure) from failure
