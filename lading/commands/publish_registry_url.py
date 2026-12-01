"""Build the crates.io archive URL for a validated crate identity.

The registry adapter uses this constructor to pin lookups to the
static crates.io archive host and reject names or versions that are
invalid archive path components.
"""

import re

from lading.commands.publish_errors import PublishedArchiveUnavailableError

_ARCHIVE_HOST = "https://static.crates.io/crates"
# What Cargo itself accepts, so a value outside it cannot be a published crate
# and must never be interpolated into a URL.
_CRATE_NAME = re.compile(r"[A-Za-z0-9_-]+")
_CRATE_VERSION = re.compile(r"[0-9A-Za-z.+-]+")


def crates_io_archive_url(name: str, version: str) -> str:
    """Return the static-host URL of a published crate archive.

    Parameters
    ----------
    name : str
        The crate's package name.
    version : str
        The crate's version.

    Returns
    -------
    str
        The ``https`` URL of ``<name>-<version>.crate``.

    Raises
    ------
    PublishedArchiveUnavailableError
        If ``name`` or ``version`` could not be a crates.io crate, which would
        otherwise let it alter the URL's path.

    Examples
    --------
    >>> crates_io_archive_url("wireframe_testing", "0.4.0-alpha1")
    'https://static.crates.io/crates/wireframe_testing/wireframe_testing-0.4.0-alpha1.crate'
    """
    if not _CRATE_NAME.fullmatch(name) or not _CRATE_VERSION.fullmatch(version):
        message = f"Cannot look up crate {name!r} version {version!r} on crates.io"
        raise PublishedArchiveUnavailableError(message)
    return f"{_ARCHIVE_HOST}/{name}/{name}-{version}.crate"
