"""Fetch and hash one crates.io archive response.

The registry adapter supplies the opener and deadline. This module
bounds the response size and checks its declared length while hashing,
then reports either the digest, a missing version or a fetch failure.
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import hashlib
import http
import http.client
import time
import typing as typ
import urllib.error
import urllib.request

from lading.commands.publish_errors import PublishedArchiveUnavailableError
from lading.commands.publish_registry_reads import (
    REQUEST_TIMEOUT_SECONDS,
    BudgetExhaustedError,
    Deadline,
    Response,
    declared_length,
    read_chunk,
)

_USER_AGENT = "lading"

# crates.io accepts uploads of 10 MiB unless a crate is granted more.
_MAX_ARCHIVE_BYTES = 256 * 1024 * 1024


class _Opener(typ.Protocol):
    """Callable that opens a request and yields a readable response."""

    def __call__(
        self, request: urllib.request.Request, /, *, timeout: float
    ) -> contextlib.AbstractContextManager[Response]:
        """Open ``request`` and return a context manager over its response."""


def _hash_response(response: Response, *, url: str, deadline: Deadline) -> str:
    """Hash ``response`` as it streams, within the size cap and the time budget.

    Returns
    -------
    str
        The lowercase hex SHA-256 of the whole body.

    Raises
    ------
    PublishedArchiveUnavailableError
        If the body exceeds the size cap.
    http.client.IncompleteRead
        If fewer bytes arrived than ``Content-Length`` promised, so the caller
        retries rather than trusting a truncated archive.
    """
    digest = hashlib.sha256()
    total = 0
    while chunk := read_chunk(response, deadline):
        total += len(chunk)
        if total > _MAX_ARCHIVE_BYTES:
            message = f"Published archive at {url} exceeds {_MAX_ARCHIVE_BYTES} bytes"
            raise PublishedArchiveUnavailableError(message)
        digest.update(chunk)
    declared = declared_length(response)
    if declared is not None and total < declared:
        nothing_received_back = b""
        raise http.client.IncompleteRead(nothing_received_back, declared - total)
    return digest.hexdigest()


@dc.dataclass(frozen=True, slots=True)
class FetchTransport:
    """The seams :func:`fetch_crates_io_digest` reaches the network through.

    Attributes
    ----------
    opener : _Opener
        Opens a request; tests substitute a fake so nothing touches the network.
    sleep : Callable[[float], None]
        Waits between retries; tests substitute a recorder.
    clock : Callable[[], float]
        Monotonic clock the total time budget is measured with.
    """

    # The URL handed to it is always built by `crates_io_archive_url`: a fixed
    # https host plus a validated name and version.
    opener: _Opener = urllib.request.urlopen  # ruff: ignore[suspicious-url-open-usage] -- fixed https host
    sleep: cabc.Callable[[float], None] = time.sleep
    clock: cabc.Callable[[], float] = time.monotonic


def _open_and_hash(
    url: str, transport: FetchTransport, deadline: Deadline
) -> str | None:
    """Make one request; return the digest, or ``None`` for a 404."""
    # The URL comes from `crates_io_archive_url`: a fixed https host.
    request = urllib.request.Request(  # ruff: ignore[suspicious-url-open-usage] -- fixed https host
        url, headers={"User-Agent": _USER_AGENT}
    )
    timeout = min(REQUEST_TIMEOUT_SECONDS, deadline.remaining())
    try:
        with transport.opener(request, timeout=timeout) as response:
            deadline.check()  # Connecting and reading headers used the budget too.
            return _hash_response(response, url=url, deadline=deadline)
    except urllib.error.HTTPError as error:
        # The error owns the response, which `urlopen` raised before the `with`
        # could close it; the status and headers stay readable once closed.
        error.close()
        if error.code == http.HTTPStatus.NOT_FOUND:
            return None
        raise
    except OSError as error:
        # A timeout while connecting or reading headers that spent the budget is
        # the budget expiring, whatever urllib wrapped it in; it is never a 404.
        if not isinstance(error, BudgetExhaustedError):
            deadline.check()
        raise


def fetch_once(url: str, transport: FetchTransport, deadline: Deadline) -> str | None:
    """Make one request within the budget.

    Returns
    -------
    str | None
        The SHA-256 of the response body, or ``None`` for a 404.
    """
    deadline.check()
    result = _open_and_hash(url, transport, deadline)
    # Reads are bounded one by one and closing not at all, so a late end of
    # body, a late 404 or a slow close is the budget expiring, never a result.
    deadline.check()
    return result
