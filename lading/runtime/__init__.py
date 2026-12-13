"""Runtime ports and adapters for external process execution.

Use this package at command boundaries that need to run external programs while
remaining testable. :class:`CommandRunner` is the port that command workflows
depend on. :class:`CommandContext` carries the concrete settings the default
adapter needs, including working directory, environment, and optional stdin.
:func:`subprocess_runner` is the production entry point: it runs a command
through cuprum, mirrors the requested streams, and returns captured stdout and
stderr.

Tests can swap in another :class:`CommandRunner` without changing production
modules. For example:

.. code-block:: python

    from lading.runtime import CommandSpawnError, subprocess_runner

    try:
        exit_code, stdout, stderr = subprocess_runner(["cargo", "metadata"])
    except CommandSpawnError as exc:
        raise RuntimeError("cargo could not be started") from exc
"""

from lading.exceptions import LadingError
from lading.runtime.command_context import CommandContext
from lading.runtime.command_errors import (
    CommandDrainError,
    CommandError,
    CommandPreparationError,
    CommandSpawnError,
    CommandTimeoutError,
)
from lading.runtime.runner import CaptureControls, CommandRunner, coerce_text
from lading.runtime.subprocess_runner import subprocess_runner

__all__ = [
    "CaptureControls",
    "CommandContext",
    "CommandDrainError",
    "CommandError",
    "CommandPreparationError",
    "CommandRunner",
    "CommandSpawnError",
    "CommandTimeoutError",
    "LadingError",
    "coerce_text",
    "subprocess_runner",
]
