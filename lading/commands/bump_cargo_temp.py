"""Choose and recheck the temporary parent for a confined Cargo session.

The session's private ``CARGO_HOME`` and temporary directory must lie outside
the checkout. Choosing the parent before allocating keeps a checkout-local
``TMPDIR`` (or a Windows ``TMP``/``TEMP``) from defeating the session: the
containment check would otherwise reject a directory ``tempfile`` had already
created inside the workspace. This module owns that selection and the
defensive recheck the session runs after allocation.

Examples
--------
>>> import tempfile
>>> with tempfile.TemporaryDirectory() as directory:
...     root = Path(directory)
...     selected = select_temp_parent(root, {"TMPDIR": directory})
...     selected == root.resolve()
False
"""

import collections.abc as cabc
import os
import tempfile
from pathlib import Path

from lading.utils.confinement import BumpPreflightError

__all__ = ["is_within", "require_outside_workspace", "select_temp_parent"]

#: Fallback search roots, used after the environment's own temporary directory.
#: They are search roots, not fixed files written through: the session allocates
#: a fresh private directory beneath whichever qualifies.
_POSIX_FALLBACK_ROOTS: cabc.Sequence[Path] = (
    Path("/var/tmp"),  # ruff: ignore[hardcoded-temp-file]  # search root
    Path("/tmp"),  # ruff: ignore[hardcoded-temp-file]  # search root
)


def select_temp_parent(
    workspace_root: Path,
    environ: cabc.Mapping[str, str],
) -> Path:
    """Return a writable temporary parent outside the checkout.

    Each candidate is measured against the checkout and writability; the first
    that qualifies is returned. ``environ`` supplies ``TMPDIR`` and, on
    Windows, ``TEMP``/``TMP``; the POSIX fallback roots are tried last.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root the parent must lie outside.
    environ : cabc.Mapping[str, str]
        Environment naming the temporary directories to prefer.

    Returns
    -------
    Path
        An existing, writable directory outside ``workspace_root``.

    Raises
    ------
    BumpPreflightError
        If no candidate directory lies outside the checkout and is writable.
    """
    resolved_root = workspace_root.resolve()
    explicit: list[Path] = []
    tmpdir = environ.get("TMPDIR")
    if tmpdir:
        explicit.append(Path(tmpdir))
    explicit.extend(_extra_temp_roots(environ))
    explicit.extend(_POSIX_FALLBACK_ROOTS)
    # The explicit TMPDIR/TEMP/TMP values, then the POSIX fallbacks, are tried
    # before querying the process-global temporary directory, so a candidate
    # the operator named is returned without ever reaching that lookup. The
    # lookup may resolve inside the checkout; a raising one is reported by
    # _global_temp_root as a preflight error rather than an empty list.
    for candidate in explicit:
        if _is_eligible(candidate, resolved_root):
            return candidate.resolve()
    global_default = _global_temp_root()
    if global_default is not None and _is_eligible(global_default, resolved_root):
        return global_default.resolve()
    message = (
        "no writable temporary directory lies outside the workspace root "
        f"{workspace_root}; set TMPDIR (or TEMP on Windows) to a writable "
        "directory outside the checkout so the bump can create its private "
        "Cargo home"
    )
    raise BumpPreflightError(message)


def _global_temp_root() -> Path | None:
    """Return ``tempfile.gettempdir()``, or :data:`None` when it resolves empty.

    A lookup that *raises* is propagated rather than swallowed, so a broken
    temporary environment is reported with its cause instead of looking like an
    exhausted candidate list.

    Returns
    -------
    Path | None
        The process-global temporary directory, or :data:`None` when the lookup
        yields an empty value.

    Raises
    ------
    BumpPreflightError
        If the process-global lookup raises, with the original error as cause.
    """
    try:
        value = tempfile.gettempdir()
    except (OSError, RuntimeError) as exc:
        message = f"cannot determine the process temporary directory: {exc}"
        raise BumpPreflightError(message) from exc
    return Path(value) if value else None


def _extra_temp_roots(environ: cabc.Mapping[str, str]) -> tuple[Path, ...]:
    """Return the ``TEMP`` and ``TMP`` roots ``environ`` names, if any.

    ``tempfile.gettempdir()`` may already return one of these, but if it does
    not (for example when ``TMPDIR`` names a checkout-local directory it chose
    first), these can still name an eligible external directory.

    Returns
    -------
    tuple[Path, ...]
        Each non-empty ``TEMP``/``TMP`` value as a path.
    """
    roots: list[Path] = []
    for name in ("TEMP", "TMP"):
        value = environ.get(name)
        if value:
            roots.append(Path(value))
    return tuple(roots)


def _is_eligible(candidate: Path, resolved_root: Path) -> bool:
    """Return whether ``candidate`` is an existing writable external directory.

    Returns
    -------
    bool
        ``True`` when the candidate is a directory outside the checkout with
        write and search permission.
    """
    if not candidate.is_dir():
        return False
    resolved = candidate.resolve()
    if is_within(resolved, resolved_root):
        return False
    return os.access(resolved, os.W_OK | os.X_OK)


def is_within(candidate: Path, root: Path) -> bool:
    """Return whether ``candidate`` is ``root`` or beneath it.

    Parameters
    ----------
    candidate : Path
        Path to test.
    root : Path
        Directory that may contain ``candidate``.

    Returns
    -------
    bool
        ``True`` when ``candidate`` is ``root`` or a descendant of it.
    """
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def require_outside_workspace(base_dir: Path, workspace_root: Path) -> None:
    """Reject a session temporary directory inside the checkout.

    The private Cargo home must not sit inside the workspace: a later walk, or
    Cargo itself, would then treat it as workspace content, and the trust
    preflight's ancestor scan would see it. Selection chooses an external parent
    before allocation, so this is a defensive recheck against a parent swapped
    for a symlink between selection and creation.

    Raises
    ------
    BumpPreflightError
        If ``base_dir`` lies inside ``workspace_root``, or either path cannot
        be resolved (the resolution failure is preserved as the cause).
    """
    try:
        resolved_root = workspace_root.resolve()
        resolved_base = base_dir.resolve()
    except OSError as exc:
        message = (
            "cannot resolve the bump session temporary directory "
            f"{base_dir} against the workspace root {workspace_root}: {exc}"
        )
        raise BumpPreflightError(message) from exc
    if is_within(resolved_base, resolved_root):
        message = (
            "the bump session's temporary directory must lie outside the "
            f"workspace root {workspace_root}: {base_dir}"
        )
        raise BumpPreflightError(message)
