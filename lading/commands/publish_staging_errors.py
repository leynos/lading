"""Errors shared by the publish staging modules."""

from lading.commands.publish_manifest import PublishPreparationError


class StagingConfigurationRefusedError(PublishPreparationError):
    """The requested staging configuration cannot be used.

    It marks the failures a caller can fix by changing options or exclusions,
    so the recorded outcome is ``rejected``. A copy that fails for any other
    reason stays a plain :class:`PublishPreparationError` and is recorded as
    ``failed``.
    """
