"""Tests for the release-provenance decision and version resolution."""

import dataclasses as dc
from pathlib import Path

import pytest

from lading.commands import (
    publish_provenance,
    publish_provenance_manifest,
    publish_provenance_version,
)
from lading.commands.publish_errors import PublishProvenanceError

from .provenance_workspace_doubles import write_workspace_manifest


@dc.dataclass(frozen=True, slots=True)
class _PrecedenceCase:
    """One row of the flag-versus-setting precedence table."""

    override: bool | None
    configured: bool
    expected_enabled: bool


@pytest.mark.parametrize(
    "case",
    [
        _PrecedenceCase(override=None, configured=False, expected_enabled=False),
        _PrecedenceCase(override=None, configured=True, expected_enabled=True),
        _PrecedenceCase(override=True, configured=False, expected_enabled=True),
        _PrecedenceCase(override=False, configured=True, expected_enabled=False),
    ],
    ids=["unset-off", "unset-on", "flag-enables", "flag-disables"],
)
def test_resolve_provenance_precedence(case: _PrecedenceCase) -> None:
    """The flag overrides the setting in both directions; absence defers to it."""
    decision = publish_provenance.resolve_provenance(
        override=case.override, configured=case.configured
    )

    assert decision.enabled is case.expected_enabled, "the resolved value is wrong"
    expected_source = (
        publish_provenance.ProvenanceSource.CONFIGURATION
        if case.override is None
        else publish_provenance.ProvenanceSource.COMMAND_LINE
    )
    assert decision.source is expected_source, "the deciding input was mislabelled"


def test_provenance_decision_only_applies_to_live_publishes() -> None:
    """A dry run never applies an enabled check."""
    decision = publish_provenance.resolve_provenance(override=True, configured=False)

    assert decision.applies_to(live=True) is True, "a live publish must apply it"
    assert decision.applies_to(live=False) is False, "a dry run must never apply it"


def test_provenance_source_description_names_the_deciding_input() -> None:
    """Each source renders the phrase the publish log prints."""
    decision = publish_provenance.resolve_provenance(override=None, configured=True)

    assert decision.description == (
        "the lading.toml [publish.provenance] require_tag setting"
    ), "the configuration source phrase is wrong"


def test_read_release_version_prefers_the_workspace_table(tmp_path: Path) -> None:
    """``[workspace.package].version`` wins over ``[package].version``."""
    write_workspace_manifest(
        tmp_path,
        '[workspace.package]\nversion = "0.10.0"\n[package]\nversion = "9.9.9"\n',
    )

    version = publish_provenance_manifest.CargoManifestVersionSource(
        tmp_path
    ).declared_version()

    assert version == "0.10.0", "the workspace package version must win"


def test_read_release_version_falls_back_to_the_package_table(tmp_path: Path) -> None:
    """A single-package repository declares ``[package].version``."""
    write_workspace_manifest(tmp_path, '[package]\nname = "tool"\nversion = "1.2.3"\n')

    version = publish_provenance_manifest.CargoManifestVersionSource(
        tmp_path
    ).declared_version()

    assert version == "1.2.3", "the package version must be the fallback"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("[workspace]\nmembers = []\n", "neither"),
        ("[workspace.package]\nversion = 3\n", "Integer"),
        ("[workspace.package]\nversion = true\n", "bool"),
        ("[workspace.package\nversion = ", "Failed to parse"),
    ],
    ids=["no-version", "non-string", "boolean", "unparseable"],
)
def test_read_release_version_reports_manifest_problems(
    tmp_path: Path, content: str, expected: str
) -> None:
    """Every manifest problem surfaces as a provenance failure naming the cause."""
    write_workspace_manifest(tmp_path, content)

    with pytest.raises(PublishProvenanceError, match=expected):
        publish_provenance_manifest.CargoManifestVersionSource(
            tmp_path
        ).declared_version()


@pytest.mark.parametrize(
    "version",
    [
        "01.2.3",
        "1.2.3-01",
        "1.2.3-alpha..1",
        "1.2.3-",
        "1.2",
        "1\u0662.2.3",
        "1.2.3-1\u0662",
    ],
    ids=[
        "leading-zero-core",
        "leading-zero-prerelease",
        "empty-identifier",
        "empty-suffix",
        "short",
        "non-ascii-core",
        "non-ascii-prerelease",
    ],
)
def test_validate_release_version_rejects_versions_semver_forbids(
    version: str,
) -> None:
    """A version no published release could carry is refused by the policy."""
    with pytest.raises(PublishProvenanceError, match="not a semantic version"):
        publish_provenance_version.validate_release_version(version)


@pytest.mark.parametrize(
    "version",
    ["1.2.3-rc.1+build.7", "0.0.0", "1.0.0-0.3.7", "1.0.0+x.7"],
    ids=["prerelease-and-build", "zeroes", "numeric-identifiers", "build-only"],
)
def test_validate_release_version_accepts_full_semver(version: str) -> None:
    """The strict grammar still accepts every form SemVer allows."""
    assert publish_provenance_version.validate_release_version(version) == version, (
        "a valid SemVer version must be returned unchanged"
    )


def test_the_manifest_source_returns_the_declared_version_unvalidated(
    tmp_path: Path,
) -> None:
    """The adapter reads the manifest; the policy decides what the text means."""
    write_workspace_manifest(tmp_path, '[workspace.package]\nversion = "01.2.3"\n')

    declared = publish_provenance_manifest.CargoManifestVersionSource(
        tmp_path
    ).declared_version()

    assert declared == "01.2.3", (
        "the adapter must return the declared text, leaving validation to the policy"
    )


def test_read_release_version_reports_a_missing_manifest(tmp_path: Path) -> None:
    """A missing manifest is a provenance failure, not an absent version."""
    with pytest.raises(PublishProvenanceError, match="Failed to read"):
        publish_provenance_manifest.CargoManifestVersionSource(
            tmp_path
        ).declared_version()


def test_render_release_tag_reports_an_unusable_pattern() -> None:
    """A pattern without the placeholder cannot render a tag."""
    with pytest.raises(PublishProvenanceError, match="exactly once"):
        publish_provenance_version.render_release_tag("release", "1.0.0")
