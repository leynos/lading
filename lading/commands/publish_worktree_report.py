"""Bound the path lists reported by publication's working-tree guards.

Format advice and a limited sample of offending paths so large trees
remain readable. The guard provides the entries and decides whether
to refuse publication.
"""

import collections.abc as cabc

_PATH_LIMIT = 20


def _bounded_report[T](
    advice: str,
    header: str,
    entries: cabc.Sequence[T],
    *,
    render: cabc.Callable[[T], str],
) -> str:
    """Return advice, a header, and at most twenty rendered entries.

    Returns
    -------
    str
        The report, with a remainder line when ``entries`` exceeds the limit.
    """
    shown = entries[:_PATH_LIMIT]
    lines = [advice, header, *(f"- {render(entry)}" for entry in shown)]
    remainder = len(entries) - len(shown)
    if remainder:
        lines.append(f"- ... and {remainder} more")
    return "\n".join(lines)


__all__ = ["_bounded_report"]
