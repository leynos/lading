"""Tests for ``[bump.documentation]`` configuration parsing."""

import textwrap
from pathlib import Path

import pytest

from lading import config as config_module


def _write_config(tmp_path: Path, body: str) -> None:
    """Write a ``lading.toml`` with ``body`` into ``tmp_path``."""
    (tmp_path / config_module.CONFIG_FILENAME).write_text(
        textwrap.dedent(body).lstrip(), encoding="utf-8"
    )


def test_load_configuration_parses_documentation_globs_and_exclude(
    tmp_path: Path,
) -> None:
    """The loader preserves the configured glob and exclusion order."""
    _write_config(
        tmp_path,
        """
        [bump.documentation]
        globs = ["README.md", "docs/**/*.md"]
        exclude = ["docs/*-migration-guide.md"]
        """,
    )

    documentation = config_module.load_configuration(tmp_path).bump.documentation

    assert documentation.globs == ("README.md", "docs/**/*.md"), (
        "bump.documentation.globs must preserve the configured glob order"
    )
    assert documentation.exclude == ("docs/*-migration-guide.md",), (
        "bump.documentation.exclude must preserve the configured glob order"
    )


def test_documentation_config_defaults_exclude() -> None:
    """A missing or explicit null exclusion list is empty."""
    missing = config_module.DocumentationConfig.from_mapping({})
    explicit_null = config_module.DocumentationConfig.from_mapping({"exclude": None})

    assert not missing.exclude, "a missing exclude key must default to an empty tuple"
    assert not explicit_null.exclude, "an explicit None must coerce to an empty tuple"


def test_documentation_config_coerces_exclude() -> None:
    """Documentation exclusions preserve order, duplicates, and shorthand forms."""
    configuration = config_module.DocumentationConfig.from_mapping({
        "exclude": ["docs/a.md", "docs/b.md", "docs/a.md"],
    })

    assert configuration.exclude == ("docs/a.md", "docs/b.md", "docs/a.md"), (
        "exclude must preserve the configured order and duplicates"
    )
    assert config_module.DocumentationConfig.from_mapping({
        "exclude": "README.md",
    }).exclude == ("README.md",), "a bare string must coerce to a one-item tuple"


def test_documentation_config_rejects_non_string_exclude() -> None:
    """A non-string exclusion reports its indexed field path exactly."""
    with pytest.raises(
        config_module.ConfigurationError,
        match=(
            r"^bump\.documentation\.exclude\[0\] must be a string; "
            r"received int\.$"
        ),
    ):
        config_module.DocumentationConfig.from_mapping({"exclude": [1]})


def test_documentation_config_rejects_unknown_keys() -> None:
    """An unrelated documentation key is still rejected by name."""
    with pytest.raises(
        config_module.ConfigurationError,
        match=r"^Unknown bump\.documentation option\(s\): unexpected\.$",
    ):
        config_module.DocumentationConfig.from_mapping({"unexpected": "value"})
