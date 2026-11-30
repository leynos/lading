"""Tests for ``[publish.provenance]`` configuration parsing and validation."""

import collections.abc as cabc
import typing as typ

import pytest

from lading import config as config_module
from lading.exceptions import ConfigurationError


def test_provenance_defaults_disable_the_check() -> None:
    """The default configuration leaves release provenance unverified."""
    provenance = config_module.ProvenanceConfig.from_mapping(None)

    assert provenance.require_tag is False, "the check must default to disabled"
    assert provenance.tag_pattern == "v{version}", "the tag pattern default is wrong"
    assert provenance.remote == "origin", "the remote default is wrong"


def test_provenance_parses_every_supported_key() -> None:
    """Each documented key is accepted and preserved."""
    provenance = config_module.ProvenanceConfig.from_mapping({
        "require_tag": True,
        "tag_pattern": "release-{version}",
        "remote": "upstream",
    })

    assert provenance.require_tag is True, "require_tag must be preserved"
    assert provenance.tag_pattern == "release-{version}", (
        "a custom tag pattern must be preserved"
    )
    assert provenance.remote == "upstream", "a custom remote must be preserved"


def test_publish_config_parses_the_nested_table() -> None:
    """``[publish.provenance]`` is reachable through ``PublishConfig``."""
    publish_config = config_module.PublishConfig.from_mapping({
        "provenance": {"require_tag": True}
    })

    assert publish_config.provenance.require_tag is True, (
        "the nested table must reach PublishConfig"
    )


def test_lading_config_parses_the_nested_table() -> None:
    """The root configuration exposes the provenance settings."""
    configuration = config_module.LadingConfig.from_mapping({
        "publish": {"provenance": {"remote": "fork"}}
    })

    assert configuration.publish.provenance.remote == "fork", (
        "the nested table must reach the root configuration"
    )


def test_publish_keys_advertise_provenance() -> None:
    """The documented publish keys include the nested table."""
    assert "provenance" in config_module.PUBLISH_TOML_KEYS, (
        "the documented publish keys must include the nested table"
    )


@pytest.mark.parametrize(
    ("mapping", "expected"),
    [
        ({"require_tagg": True}, "Unknown publish.provenance"),
        ({"require_tag": "yes"}, "must be a boolean"),
        ({"tag_pattern": 3}, "must be a string"),
        ({"tag_pattern": "release"}, "exactly one {version} placeholder"),
        ({"tag_pattern": "{version}{version}"}, "exactly one {version} placeholder"),
        ({"tag_pattern": "{version}-{arch}"}, "must not contain braces"),
        ({"remote": 7}, "must be a string"),
        ({"remote": ""}, "must be a git remote name"),
        ({"remote": "-origin"}, "must be a git remote name"),
        ({"remote": "https://example.com/x.git"}, "must be a git remote name"),
        ({"remote": "git@github.com:owner/x.git"}, "must be a git remote name"),
        ({"remote": ".."}, "must be a git remote name"),
    ],
)
def test_provenance_rejects_invalid_configuration(
    mapping: cabc.Mapping[str, object], expected: str
) -> None:
    """Unknown keys and invalid values are rejected with the field path."""
    with pytest.raises(ConfigurationError, match=expected):
        config_module.ProvenanceConfig.from_mapping(mapping)


def test_provenance_rejects_a_non_table() -> None:
    """A scalar where a table belongs is rejected, not ignored."""
    scalar = typ.cast("cabc.Mapping[str, typ.Any]", "not-a-table")

    with pytest.raises(ConfigurationError, match="must be a mapping"):
        config_module.ProvenanceConfig.from_mapping(scalar)


def test_provenance_rejects_an_unknown_key_inside_the_publish_table() -> None:
    """The nested table's keys are not confused with ``[publish]`` keys."""
    with pytest.raises(ConfigurationError, match=r"Unknown publish\.provenance"):
        config_module.PublishConfig.from_mapping({"provenance": {"tag": "v{version}"}})
