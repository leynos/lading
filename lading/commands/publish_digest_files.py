"""Read and write digest files and hash the local crate archive.

The publication coordinator loads the expected digest file through
this adapter and delegates parsing to publish_digests. The archive
verifier and the digest recorder use its streaming SHA-256 reader for the Cargo
output, and the recorder writes its file through it.
"""

import collections.abc as cabc
import hashlib
import tempfile
from pathlib import Path

from lading.commands.publish_digests import (
    ExpectedDigests,
    format_digest_text,
    parse_digest_text,
)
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


def write_digests(
    path: Path,
    digests: cabc.Mapping[str, str],
    *,
    redact: cabc.Callable[[str], str] = str,
) -> None:
    """Write ``digests`` to ``path``, replacing it in one step.

    A reader never sees a partly written file: the text goes to a temporary
    file beside ``path`` which then replaces it. Missing parent directories
    are created.

    Parameters
    ----------
    path : Path
        The ``--record-digests`` file.
    digests : Mapping[str, str]
        Lowercase digests keyed by archive file name, in the order to write.
    redact : Callable[[str], str]
        Prepare the displayed path and filesystem error for diagnostics.

    Raises
    ------
    ExpectedDigestsError
        If the file cannot be written.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as directory:
            staged = Path(directory) / path.name
            staged.write_text(format_digest_text(digests), encoding="utf-8", newline="")
            staged.replace(path)
    except OSError as exc:
        message = (
            f"Cannot write recorded digests to {redact(str(path))}: {redact(str(exc))}"
        )
        raise ExpectedDigestsError(message) from exc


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
