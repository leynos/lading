"""Resolve the Cargo home directory Cargo would use for one command.

Cargo treats ``CARGO_HOME`` as an absolute directory, joins a relative value to
the command's working directory, and never expands ``~``. During publication
the working directory is the staged crate directory, so callers pass that
directory (or the workspace root when no crate is known) as the base.

Examples
--------
>>> from pathlib import Path
>>> home, is_relative = resolve_cargo_home(
...     {"CARGO_HOME": "/cache/cargo"}, base=Path("/workspace")
... )
>>> str(home), is_relative
('/cache/cargo', False)
"""

import collections.abc as cabc
from pathlib import Path


def resolve_cargo_home(
    environ: cabc.Mapping[str, str], *, base: Path
) -> tuple[Path, bool]:
    """Return the Cargo home Cargo would use and whether it was relative.

    Parameters
    ----------
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.
    base : Path
        Directory a relative ``CARGO_HOME`` is resolved against. Cargo resolves
        it against each command's working directory, which during publication
        is the staged crate directory.

    Returns
    -------
    tuple[Path, bool]
        The effective Cargo home and whether the configured value was
        relative. An unset or empty ``CARGO_HOME`` yields
        ``Path.home() / ".cargo"`` and :data:`False`.

    Examples
    --------
    >>> home, is_relative = resolve_cargo_home(
    ...     {"CARGO_HOME": "/cache/cargo"}, base=Path("/workspace")
    ... )
    >>> str(home), is_relative
    ('/cache/cargo', False)
    >>> home, is_relative = resolve_cargo_home(
    ...     {"CARGO_HOME": "cargo"}, base=Path("/workspace")
    ... )
    >>> str(home), is_relative
    ('/workspace/cargo', True)
    """
    configured = environ.get("CARGO_HOME")
    if not configured:
        return Path.home() / ".cargo", False
    home = Path(configured)
    if home.is_absolute():
        return home, False
    # Cargo joins a relative CARGO_HOME to its working directory and never
    # expands ``~``, so mirror that resolution instead of calling ``expanduser``.
    return base / home, True


__all__ = ["resolve_cargo_home"]
