"""Render checked archive outcomes in the publication summary.

Show the verifier's recorded outcomes without performing checks.
The publication coordinator joins these lines with the plan and the
staging result after the staging context has finished cleanup.
"""

import typing as typ

from lading.commands.publish_staging_types import format_preparation_summary

if typ.TYPE_CHECKING:
    from lading.commands.publish_archive_check import ArchiveVerifier
    from lading.commands.publish_digest_record import RecordedDigests
    from lading.commands.publish_staging import StagedWorkspace


def archive_summary(verifier: ArchiveVerifier) -> tuple[str, ...]:
    """Render the verifier's outcomes for the publish summary.

    Returns
    -------
    tuple[str, ...]
        A header naming the digest file, then one line per decided crate.
    """
    header = f"Archive checks against {verifier.expected.source}:"
    lines = (
        f"- {decided.crate} {decided.version}: {decided.outcome.value} "
        f"({decided.detail})"
        for decided in verifier.recorder.outcomes
    )
    return (header, *lines)


def recorded_summary(recorded: RecordedDigests) -> tuple[str, ...]:
    """Render what a recording run wrote for the publish summary.

    Returns
    -------
    tuple[str, ...]
        A header naming the file, then one line per archive.
    """
    header = f"Archive digests recorded to {recorded.path}:"
    lines = (f"- {name} {digest}" for name, digest in recorded.digests.items())
    return (header, *lines)


def render_summary(
    plan_message: str,
    staged: StagedWorkspace,
    verifier: ArchiveVerifier | None,
    recorded: RecordedDigests | None = None,
) -> str:
    """Join the plan, staging fate, and archive results into the run summary.

    Called after the staging block ends, not inside it: the removal happens as
    the block exits and can fail, so asking about it from within would report
    a tree as gone whenever `shutil.rmtree` raised.

    Returns
    -------
    str
        The plan, then the staging summary, then any archive-check or
        recorded-digest lines.
    """
    lines = format_preparation_summary(staged.preparation, retained=staged.retained)
    if verifier is not None:
        lines = (*lines, "", *archive_summary(verifier))
    if recorded is not None:
        lines = (*lines, "", *recorded_summary(recorded))
    return f"{plan_message}\n\n" + "\n".join(lines)
