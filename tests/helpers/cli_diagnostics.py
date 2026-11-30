"""Normalize Rich-rendered CLI streams captured from a Cyclopts invocation.

Cyclopts renders errors and help through Rich, so a captured stream carries
ANSI colour sequences, box-drawn panels and tables, and layout whitespace
whose width depends on the terminal. Asserting on the raw text would make a
test depend on the environment rather than on the diagnostic or the
description. :func:`normalize_diagnostic` reduces either stream to its words
while leaving the message intact; :func:`normalize_help_output` names that same
reduction for the help surface.

Command summaries are lading's own plain text and are asserted verbatim, so a
regression that wrapped or coloured them would still fail.
"""

import re

# CSI sequences: ESC '[' parameters intermediates final-byte. Rich emits these
# for colour and for cursor movement; neither carries meaning for an assertion.
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# The box-drawing block Rich uses for panels, plus the horizontal rules it
# repeats to the terminal width.
_BOX_DRAWING = re.compile(r"[─-╿]")
_WHITESPACE = re.compile(r"\s+")


def normalize_diagnostic(text: str) -> str:
    r"""Reduce a Rich-rendered diagnostic to its message text.

    Parameters
    ----------
    text : str
        Captured stdout or stderr from a Cyclopts invocation.

    Returns
    -------
    str
        The text with ANSI escapes and box-drawing characters removed and
        whitespace runs collapsed to single spaces.

    Examples
    --------
    >>> normalize_diagnostic("\x1b[31m│ Unknown command \x1b[0m│")
    'Unknown command'
    """
    without_ansi = _ANSI_ESCAPE.sub("", text)
    without_box = _BOX_DRAWING.sub(" ", without_ansi)
    return _WHITESPACE.sub(" ", without_box).strip()


# The title Cyclopts gives the panel that lists a command's parameters. Rich
# draws it inside a box, so after :func:`normalize_diagnostic` it appears as a
# plain word surrounded by single spaces.
_PARAMETERS_PANEL = " Parameters "


def normalize_help_output(text: str) -> str:
    r"""Reduce Rich-rendered help output to its command description.

    Cyclopts renders command help through Rich, so a captured stream carries
    ANSI styling, box-drawn panels and tables, and line breaks chosen for the
    terminal width. The option table also interleaves option names with their
    descriptions, so a phrase match against the whole stream could succeed on
    option help rather than on the command description. This keeps the
    description that precedes the ``Parameters`` panel and normalizes it
    through :func:`normalize_diagnostic`, leaving semantic phrases intact.

    Parameters
    ----------
    text : str
        Captured stdout from a Cyclopts help invocation.

    Returns
    -------
    str
        The command description with layout and styling removed, and
        whitespace runs collapsed to single spaces.

    Examples
    --------
    >>> help_text = "\x1b[1mUsage:\x1b[0m\n  cli.py publish\n\nDescribe it."
    >>> normalize_help_output(help_text)
    'Usage: cli.py publish Describe it.'
    >>> normalize_help_output("Usage: x\n╭─ Parameters ─╮\n│ --live │")
    'Usage: x'
    """
    normalized = normalize_diagnostic(text)
    description, _, _ = normalized.partition(_PARAMETERS_PANEL)
    return description
