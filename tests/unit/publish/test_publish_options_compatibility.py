"""Compatibility tests for the positional publish option surfaces."""

from lading.cli_options import PublishFlags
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


def test_summary_json_flag_is_appended_after_keep_staging() -> None:
    """Existing positional ``PublishFlags`` callers still land on keep_staging."""
    # Deliberately positional: the legacy flag order must keep working.
    positional = (False, False, None, None, False, None, True)
    flags = PublishFlags(*positional)

    assert flags.keep_staging is True, (
        "the existing seventh positional field must remain keep_staging"
    )
    assert flags.summary_json is None, (
        "the new flag must not capture an existing positional argument"
    )
