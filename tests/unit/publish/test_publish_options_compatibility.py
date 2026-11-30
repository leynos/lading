"""Compatibility tests for the positional ``PublishOptions`` surface."""

from lading.commands import publish
from lading.commands.publish_skip import (
    SkipPreflightDecision,
    SkipPreflightSource,
)


def test_summary_json_is_appended_after_existing_fields() -> None:
    """Existing positional callers still land on ``skip_preflight``."""
    decision = SkipPreflightDecision(skip=True, source=SkipPreflightSource.COMMAND_LINE)

    # Deliberately positional: this is the legacy call shape the reordering
    # must keep working.
    positional = (
        True,
        False,
        None,
        True,
        True,
        None,
        None,
        None,
        False,
        False,
        None,
        decision,
    )
    options = publish.PublishOptions(*positional)

    assert options.skip_preflight is decision, (
        "the existing twelfth positional field must remain skip_preflight"
    )
    assert options.summary_json is None, (
        "the new option must not capture an existing positional argument"
    )
