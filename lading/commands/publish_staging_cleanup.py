"""Remove staged publish trees, including on termination.

A staged copy is the whole workspace plus its verify build, so its removal is
not best-effort: the staging context manager removes it on success, on an
exception and on ``KeyboardInterrupt``, and
:func:`install_termination_cleanup` removes it on ``SIGTERM``, which no
``atexit`` hook or ``finally`` block would reach (issue #269).

A tree is tracked in ``_ACTIVE_STAGING_ROOTS`` from before the copy starts
until after its removal succeeds, so both long windows are covered: a
termination during the copy, and one during the removal. A removal that fails
leaves the target tracked and logs the failure, rather than discarding it
silently.
"""

import contextlib
import logging
import shutil
import signal
from pathlib import Path

from lading.commands import staging_lock

LOGGER = logging.getLogger(__name__)

#: Staged trees the process is responsible for removing. A signal handler
#: installed by the command-line entry point reads this, because a terminated
#: process never reaches an ``atexit`` hook or a ``finally`` block.
_ACTIVE_STAGING_ROOTS: set[Path] = set()


def track_staging_root(cleanup_target: Path) -> None:
    """Record ``cleanup_target`` as a tree the process must remove."""
    _ACTIVE_STAGING_ROOTS.add(cleanup_target)


def remove_staged_tree(cleanup_target: Path) -> None:
    """Remove a staged tree, untracking it only once it is gone.

    An :class:`OSError` from the removal is left to propagate, and the target
    stays tracked, so a later exit hook or signal handler can try again and a
    failure is visible rather than silently forgotten. Callers that must not
    be interrupted by that use :func:`remove_staged_tree_or_report`.
    """
    # Released before the removal, not after: on Windows the open lock handle
    # would stop the directory holding it being deleted.
    staging_lock.release(cleanup_target)
    if cleanup_target.exists():
        shutil.rmtree(cleanup_target)
    _ACTIVE_STAGING_ROOTS.discard(cleanup_target)


def remove_staged_tree_or_report(cleanup_target: Path) -> bool:
    """Remove a staged tree, reporting rather than raising on failure.

    Used where an exception would displace something more important: the
    publish result the caller is waiting on, or the termination the signal
    handler is in the middle of honouring.

    Returns
    -------
    bool
        Whether the tree was removed. A retained target stays tracked.
    """
    try:
        remove_staged_tree(cleanup_target)
    except OSError:
        LOGGER.exception(
            "Could not remove the staged workspace at %s; it is left behind and "
            "still tracked. Remove it by hand if nothing else does",
            cleanup_target,
        )
        return False
    return True


def _handle_termination(signal_number: int, frame: object) -> None:
    """Remove staged trees, then let the default disposition end the process.

    Registered only by the command-line entry point. ``atexit`` hooks and
    ``finally`` blocks do not run when a process is terminated by a signal, so
    without this a SIGTERM leaves the staged copy behind.
    """
    del frame
    try:
        for cleanup_target in tuple(_ACTIVE_STAGING_ROOTS):
            LOGGER.warning(
                "Terminated; removing staged workspace at %s", cleanup_target
            )
            remove_staged_tree_or_report(cleanup_target)
    finally:
        # In a finally block so a cleanup that goes wrong still ends the
        # process. Swallowing the signal would turn a termination request
        # into a hang, which is worse than the tree it failed to remove.
        signal.signal(signal_number, signal.SIG_DFL)
        signal.raise_signal(signal_number)


def install_termination_cleanup() -> None:
    """Remove staged trees when the process is terminated.

    Called from application bootstrap rather than on import, so the exit-time
    behaviour is a visible lifecycle decision. This follows the precedent set
    for the metrics summary in ADR-004.
    """
    with contextlib.suppress(ValueError):
        # ValueError: not the main thread, where signal handlers cannot be set.
        signal.signal(signal.SIGTERM, _handle_termination)
