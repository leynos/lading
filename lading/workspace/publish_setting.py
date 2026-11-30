"""Interpret Cargo's ``package.publish`` manifest setting.

The setting is either a boolean, ``null``, or a list of registry names. The
interpreter keeps both the publishability decision and the listed names, so
publish-time checks can predict target registries without re-reading every
manifest.

Examples
--------
>>> setting = coerce_publish_setting(["crates-io"], "crate")
>>> setting.publish, setting.registries
(True, ('crates-io',))
"""

import collections.abc as cabc
import dataclasses as dc

from lading.workspace._coercion import _expect_string
from lading.workspace.models import WorkspaceModelError


@dc.dataclass(frozen=True, slots=True)
class PublishSetting:
    """The ``package.publish`` decision and any registry allowlist it names.

    Attributes
    ----------
    publish : bool
        Whether Cargo will publish the package. ``false`` and an empty list both
        disable publication.
    registries : tuple[str, ...]
        Registry names listed by the manifest, in declaration order. Empty when
        the setting does not restrict the registry.
    """

    publish: bool
    registries: tuple[str, ...] = ()


def coerce_publish_setting(value: object, package_id: str) -> PublishSetting:
    """Interpret a manifest's ``package.publish`` value.

    Parameters
    ----------
    value : object
        Decoded manifest value. Accepts ``None``, a boolean, or a sequence of
        registry names.
    package_id : str
        Package identifier used in error messages.

    Returns
    -------
    PublishSetting
        The publication decision and any registry allowlist. ``None`` and
        ``True`` both leave publication unrestricted, so ``registries`` is
        empty. ``False`` disables publication, and an empty list also disables
        it because Cargo treats a package with no permitted registry as
        unpublished. A non-empty list restricts publication to the named
        registries. An empty ``registries`` tuple therefore never means
        "publish anywhere": only ``publish`` says whether publication is
        allowed, and the two fields must be read together.

    Raises
    ------
    WorkspaceModelError
        When ``value`` is a string, bytes, or another unsupported type, or when
        a list item is not a string. Cargo rejects these manifests, so lading
        reports the package instead of guessing a policy.

    Examples
    --------
    >>> coerce_publish_setting(None, "crate")
    PublishSetting(publish=True, registries=())
    >>> coerce_publish_setting([], "crate")
    PublishSetting(publish=False, registries=())
    >>> coerce_publish_setting(["internal"], "crate").registries
    ('internal',)
    """
    match value:
        case None:
            return PublishSetting(publish=True)
        case bool():
            return PublishSetting(publish=value)
        case str() | bytes() | bytearray():
            pass
        case cabc.Sequence():
            registries = tuple(
                _expect_string(item, f"package {package_id!r} publish[]")
                for item in value
            )
            return PublishSetting(publish=bool(registries), registries=registries)
    message = (
        f"publish setting for package {package_id!r} must be false, a list, or null"
    )
    raise WorkspaceModelError(message)


__all__ = ["PublishSetting", "coerce_publish_setting"]
