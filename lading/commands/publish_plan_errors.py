"""The failure type for an unbuildable publication plan.

:class:`PublishPlanError` lives here rather than in
:mod:`lading.commands.publish_plan` so the plan module and its order-resolution
collaborator can both raise it without importing each other.
:mod:`lading.commands.publish_plan` re-exports it, so the established import
path is unchanged.

Examples
--------
>>> from lading.commands.publish_plan import PublishPlanError
>>> from lading.commands.publish_plan_errors import PublishPlanError as Canonical
>>> PublishPlanError is Canonical
True
"""

from lading.exceptions import LadingError


class PublishPlanError(LadingError):
    """Raised when the publish plan cannot be constructed.

    The publish command reports it as a pre-flight failure: no workspace is
    staged and no crate is packaged when planning cannot produce an order.
    """


__all__ = ["PublishPlanError"]
