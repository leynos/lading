"""Render a per-crate Cargo failure line for publish diagnostics."""

from lading.commands.publish_outcomes import registry_label
from lading.utils.process import with_detail


def format_cargo_failure_message(
    command: str,
    crate_name: str,
    exit_code: int,
    output: tuple[str, str],
) -> str:
    """Format a human-readable error string for a failed cargo invocation.

    Parameters
    ----------
    command : str
        Cargo subcommand that failed (``package`` or ``publish``).
    crate_name : str
        The crate's display label, typically ``name@version``.
    exit_code : int
        Non-zero process exit code.
    output : tuple[str, str]
        The captured ``(stdout, stderr)`` streams.

    Returns
    -------
    str
        The failure line with the crate label, the registry label, and the
        first non-empty output stream as detail.
    """
    stdout, stderr = output
    return with_detail(
        f"cargo {command} failed for crate {crate_name} "
        f"({registry_label(None)}) with exit code {exit_code}",
        stdout,
        stderr,
    )


__all__ = ["format_cargo_failure_message"]
