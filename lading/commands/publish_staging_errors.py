"""Distinguish a rejected staging configuration from a failed copy.

The staging checks raise StagingConfigurationRefusedError when the
caller can correct its options or exclusions. Staging telemetry uses
that distinction when it records the outcome.
"""

from lading.commands.publish_manifest import PublishPreparationError


class StagingConfigurationRefusedError(PublishPreparationError):
    """The requested staging configuration cannot be used.

    It marks the failures a caller can fix by changing options or exclusions,
    so the recorded outcome is ``rejected``. A copy that fails for any other
    reason stays a plain :class:`PublishPreparationError` and is recorded as
    ``failed``.
    """
