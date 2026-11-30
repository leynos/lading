"""Environment preparation and redacted logging for subprocess execution.

``subprocess`` insists on string values, while callers pass ``int`` or ``Path``
freely, so every value is stringified at this boundary. Environment overrides
are also the one place a secret can reach a debug log, so they are rendered
with sensitive keys replaced before they are logged.

Examples
--------
>>> normalize_environment({"PATH": "/usr/bin", "PORT": 8080})
{'PATH': '/usr/bin', 'PORT': '8080'}
>>> normalize_environment(None) is None
True
"""

import collections.abc as cabc
import logging
import os

_LOGGER = logging.getLogger(__name__)


def normalize_environment(
    env: cabc.Mapping[str, object] | None,
) -> dict[str, str] | None:
    """Return ``env`` with stringified values to satisfy ``subprocess``.

    Parameters
    ----------
    env : cabc.Mapping[str, object] | None
        Environment overrides supplied by the caller. Non-string values
        (for example ``int`` or ``Path``) are converted with ``str()``.

    Returns
    -------
    dict[str, str] | None
        String-only environment mapping, or :data:`None` to inherit the
        process environment.

    Examples
    --------
    >>> normalize_environment({"PATH": "/usr/bin", "PORT": 8080})
    {'PATH': '/usr/bin', 'PORT': '8080'}
    >>> normalize_environment(None) is None
    True
    """
    if env is None:
        return None
    # Values may be any object (callers pass ``Path``/``int`` freely);
    # ``subprocess`` insists on ``str``, so every value is stringified here.
    return {key: str(value) for key, value in env.items()}


def log_subprocess_environment(env: cabc.Mapping[str, object] | None) -> None:
    """Log the *names* of environment overrides for subprocess execution.

    Only entries whose value differs from the inherited process environment are
    reported, and only their names. A caller often passes a full copy of
    ``os.environ`` so the child receives it; logging that copy would write
    inherited credentials, and logging an override's value would write an
    explicitly supplied one. The child still receives every entry regardless of
    what is logged.

    Parameters
    ----------
    env : cabc.Mapping[str, object] | None
        Environment supplied for one invocation, or :data:`None` when the child
        inherits the process environment unchanged.
    """
    if not env:
        return
    overrides = sorted(
        key for key, value in env.items() if os.environ.get(key) != str(value)
    )
    if not overrides:
        return
    _LOGGER.debug("Subprocess environment override names: %s", overrides)


__all__ = [
    "log_subprocess_environment",
    "normalize_environment",
]
