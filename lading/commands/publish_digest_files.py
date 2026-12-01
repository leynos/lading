"""Read digest expectations and hash the local crate archive.

The publication coordinator loads the expected digest file through
this adapter and delegates parsing to publish_digests. The archive
verifier uses its streaming SHA-256 reader for the Cargo output.
"""

import collections.abc as cabc
import hashlib
from pathlib import Path

from lading.commands.publish_digests import ExpectedDigests, parse_digest_text
from lading.commands.publish_errors import ExpectedDigestsError

_READ_CHUNK_BYTES = 1024 * 1024


def sha256_file(path: Path) -> str:
    r"""Return the lowercase SHA-256 hex digest of the file at ``path``.

    The file is read in bounded chunks, so a large archive is never held in
    memory whole.

    Parameters
    ----------
    path : Path
        The file to hash.

    Returns
    -------
    str
        The 64-digit lowercase hex digest.

    Raises
    ------
    OSError
        If the file cannot be read.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as directory:
    ...     target = Path(directory) / "empty.crate"
    ...     _ = target.write_bytes(b"")
    ...     sha256_file(target)[:8]
    'e3b0c442'
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by Path.open
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_READ_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def load_expected_digests(
    path: Path, *, redact: cabc.Callable[[str], str] = str
) -> ExpectedDigests:
    r"""Read and parse the digest file at ``path``.

    Parameters
    ----------
    path : Path
        The ``--expect-digests`` file.
    redact : Callable[[str], str]
        Prepare the displayed path and filesystem error for diagnostics.

    Returns
    -------
    ExpectedDigests
        The parsed digests.

    Raises
    ------
    ExpectedDigestsError
        If the file cannot be read or decoded, or is malformed.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as directory:
    ...     target = Path(directory) / "digests.txt"
    ...     _ = target.write_text("0" * 64 + "  a-1.0.0.crate\n", encoding="utf-8")
    ...     sorted(load_expected_digests(target).digests)
    ['a-1.0.0.crate']
    """
    source = redact(str(path))
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        message = f"Cannot read expected digests from {source}: {redact(str(exc))}"
        raise ExpectedDigestsError(message) from exc
    except UnicodeDecodeError as exc:
        message = (
            f"Cannot read expected digests from {source}: "
            f"invalid UTF-8 at byte {exc.start + 1}"
        )
        raise ExpectedDigestsError(message) from None
    return ExpectedDigests(source, parse_digest_text(text, source=source))
