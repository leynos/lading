"""Bounded, credential-safe diagnostics for the provenance probes.

A configured remote may be an alias for a URL with embedded credentials, so
any Git diagnostic can carry a secret. :func:`sanitize_detail` strips URL
userinfo and bounds the text by line and character count before the detail can
reach a log line or an exception message.

Examples
--------
>>> sanitize_detail("fatal: unable to access https://user:secret@host/x.git")
'fatal: unable to access https://host/x.git'
"""

import re
import typing as typ

MAX_DETAIL_LINES: typ.Final[int] = 20
MAX_DETAIL_CHARS: typ.Final[int] = 2000
# Anchored on the literal '://' so the engine can skip quickly through a long
# diagnostic line, and greedy up to the last '@' of the authority: a password
# may itself contain an unencoded '@', and stopping at the first one would leak
# the remainder.
_URL_USERINFO: typ.Final[re.Pattern[str]] = re.compile(r"(?P<scheme>://)[^/\s]+@")
# A capture cap can cut a URL inside its authority, leaving a prefix such as
# ``https://user:secr`` or ``https://release-token``. Neither has a terminator
# to anchor on, and a truncated host cannot be told from a truncated username,
# so the whole unterminated authority is dropped rather than risk leaking a
# credential.
_TRUNCATED_AUTHORITY: typ.Final[re.Pattern[str]] = re.compile(
    r"(?P<scheme>://)[^/\s@]+$"
)


def sanitize_detail(
    text: str, *, max_lines: int = MAX_DETAIL_LINES, max_chars: int = MAX_DETAIL_CHARS
) -> str:
    r"""Return ``text`` without URL userinfo and with its tail truncated.

    Parameters
    ----------
    text : str
        Diagnostic text captured from a Git invocation or built by the caller.
    max_lines : int, optional
        Number of leading lines retained. Later lines are dropped.
    max_chars : int, optional
        Maximum characters retained once the lines are joined.

    Returns
    -------
    str
        The sanitized, bounded diagnostic; empty when ``text`` had no content.

    Examples
    --------
    >>> sanitize_detail("fatal: could not read https://user:secret@host/x.git")
    'fatal: could not read https://host/x.git'
    >>> sanitize_detail("failed: https://user:pa@ss@host/x.git")
    'failed: https://host/x.git'
    >>> sanitize_detail("failed: https://user:secr")
    'failed: https://'
    >>> sanitize_detail("failed: https://release-token")
    'failed: https://'
    >>> sanitize_detail("first\nsecond\nthird", max_lines=2)
    'first\nsecond'
    """
    redacted = _URL_USERINFO.sub(r"\g<scheme>", text)
    redacted = _TRUNCATED_AUTHORITY.sub(r"\g<scheme>", redacted)
    kept = "\n".join(line.rstrip() for line in redacted.splitlines()[:max_lines])
    trimmed = kept.strip()
    if len(trimmed) <= max_chars:
        return trimmed
    return f"{trimmed[:max_chars].rstrip()}..."


__all__ = [
    "MAX_DETAIL_CHARS",
    "MAX_DETAIL_LINES",
    "sanitize_detail",
]
