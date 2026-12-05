r"""Release-version grammar and tag rendering for the provenance check.

The provenance check publishes nothing itself; it proves that the version about
to be published can be identified publicly. This module owns the policy half of
that proof: deciding whether a declared version is a release identity, and
rendering the tag that should carry it.

Reading the manifest that declares the version is infrastructure, and lives in
:mod:`lading.commands.publish_provenance_manifest`.

Examples
--------
>>> validate_release_version("0.10.0")
'0.10.0'
>>> render_release_tag("v{version}", "0.10.0")
'v0.10.0'
>>> render_release_tag("release/{version}", "1.0.0-rc.1")
'release/1.0.0-rc.1'
"""

import re
import typing as typ

from lading.commands.publish_errors import PublishProvenanceError

VERSION_PLACEHOLDER = "{version}"

# SemVer 2.0.0, strictly. The CLI's ``VERSION_PATTERN`` accepts a wider
# grammar so an operator can pass a version lading itself does not manage, but
# a release identity must be exact: leading zeroes and empty identifiers name
# no published version, and a tag rendered from one would never match.
_SEMVER_PATTERN: typ.Final[re.Pattern[str]] = re.compile(
    r"^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
    r"(?:-(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def validate_release_version(version: str) -> str:
    """Return ``version`` when it is a release identity, otherwise refuse it.

    Parameters
    ----------
    version : str
        Version declared by the workspace.

    Returns
    -------
    str
        ``version``, unchanged.

    Raises
    ------
    PublishProvenanceError
        If ``version`` is not a semantic version in the strict grammar.

    Examples
    --------
    >>> validate_release_version("1.2.3-rc.1+build.7")
    '1.2.3-rc.1+build.7'
    """
    if _SEMVER_PATTERN.fullmatch(version):
        return version
    message = (
        f"The workspace declares version {version!r}, which is not a semantic "
        "version in the form <major>.<minor>.<patch> with optional "
        "pre-release and build segments."
    )
    raise PublishProvenanceError(message)


def render_release_tag(tag_pattern: str, version: str) -> str:
    """Return the release tag ``tag_pattern`` renders for ``version``.

    Parameters
    ----------
    tag_pattern : str
        Template containing exactly one ``{version}`` placeholder, as validated
        by :class:`lading.config_publish_preflight.ProvenanceConfig`.
    version : str
        Semantic release version substituted into the placeholder.

    Returns
    -------
    str
        The tag expected to carry ``version``.

    Raises
    ------
    PublishProvenanceError
        If ``tag_pattern`` does not contain the ``{version}`` placeholder
        exactly once. The configuration layer rejects that pattern, so this
        guard protects callers that construct the value directly.

    Examples
    --------
    >>> render_release_tag("v{version}", "0.10.0")
    'v0.10.0'
    >>> render_release_tag("release/{version}", "1.0.0-rc.1")
    'release/1.0.0-rc.1'
    """
    if tag_pattern.count(VERSION_PLACEHOLDER) != 1:
        message = (
            f"Tag pattern {tag_pattern!r} must contain the "
            f"{VERSION_PLACEHOLDER} placeholder exactly once."
        )
        raise PublishProvenanceError(message)
    return tag_pattern.replace(VERSION_PLACEHOLDER, version)


__all__ = [
    "VERSION_PLACEHOLDER",
    "render_release_tag",
    "validate_release_version",
]
