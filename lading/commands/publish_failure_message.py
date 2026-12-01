"""Describe per-crate Cargo failures for publication diagnostics.

Use CargoSubprocessResult to carry captured streams, format the registry
with publish_outcomes.registry_label and select output through
lading.utils.process. The pipeline supplies the redactor for checked runs.
"""

import collections.abc as cabc

from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.publish_outcomes import registry_label
from lading.utils.process import append_detail, selected_command_output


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
    return format_cargo_failure_detail(
        command, crate_name, CargoSubprocessResult(exit_code, *output)
    )


def format_cargo_failure_detail(
    command: str,
    crate_name: str,
    result: CargoSubprocessResult,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> str:
    """Format a failed Cargo invocation with safe detail and registry label."""
    return append_detail(
        f"cargo {command} failed for crate {crate_name} "
        f"({registry_label(None)}) with exit code {result.exit_code}",
        redact(selected_command_output(result.stdout, result.stderr)).strip(),
    )


__all__ = ["format_cargo_failure_detail", "format_cargo_failure_message"]
