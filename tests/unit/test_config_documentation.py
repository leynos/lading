"""Tests for the ``[bump.documentation]`` configuration table.

The command-language tests live here rather than in ``test_config.py`` because
that module predates the 400-line guideline and must not grow further.
"""

import textwrap
import typing as typ
from pathlib import Path

import pytest

from lading import config as config_module

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


def _write_config(tmp_path: Path, body: str) -> Path:
    """Write a ``lading.toml`` with ``body`` into ``tmp_path``."""
    config_path = tmp_path / config_module.CONFIG_FILENAME
    config_path.write_text(textwrap.dedent(body).lstrip())
    return config_path


def test_documentation_config_loads_command_languages(tmp_path: Path) -> None:
    """The table loads ordered, normalized, deduplicated fence languages."""
    _write_config(
        tmp_path,
        """
        [bump.documentation]
        globs = ["README.md", "docs/**/*.md"]
        command_languages = ["Console", "sh", "console"]
        """,
    )

    configuration = config_module.load_configuration(tmp_path)

    assert configuration.bump.documentation.globs == (
        "README.md",
        "docs/**/*.md",
    ), "bump.documentation.globs must preserve the configured glob order"
    assert configuration.bump.documentation.command_languages == (
        "console",
        "sh",
    ), (
        "bump.documentation.command_languages must lower-case entries and keep "
        "first-seen order while dropping case-insensitive duplicates"
    )


def test_documentation_config_defaults_command_languages(tmp_path: Path) -> None:
    """A missing file, table, or key leaves the language list empty."""
    configuration = config_module.load_configuration(tmp_path)

    assert not configuration.bump.documentation.command_languages, (
        "a missing lading.toml must leave command_languages empty"
    )
    assert not config_module.DocumentationConfig.from_mapping(None).command_languages, (
        "a missing documentation table must leave command_languages empty"
    )
    assert not config_module.DocumentationConfig.from_mapping({}).command_languages, (
        "an absent command_languages key must default to an empty tuple"
    )


def test_documentation_config_coerces_a_bare_command_language() -> None:
    """A bare string is accepted like the existing ``globs`` key."""
    configuration = config_module.DocumentationConfig.from_mapping({
        "command_languages": "console"
    })

    assert configuration.command_languages == ("console",), (
        "a bare command_languages string must coerce to a one-element tuple"
    )


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(
            [""],
            "bump.documentation.command_languages[0] must be non-blank.",
            id="blank",
        ),
        pytest.param(
            ["   "],
            "bump.documentation.command_languages[0] must be non-blank.",
            id="whitespace-only",
        ),
        pytest.param(
            ["co nsole"],
            "bump.documentation.command_languages[0] must not contain whitespace.",
            id="embedded-whitespace",
        ),
        pytest.param(
            ["console "],
            "bump.documentation.command_languages[0] must not contain whitespace.",
            id="trailing-whitespace",
        ),
        pytest.param(
            ["a`b"],
            "bump.documentation.command_languages[0] must not contain a backtick.",
            id="backtick",
        ),
        pytest.param(
            ["toml"],
            'bump.documentation.command_languages[0] must not be "toml"; '
            "TOML fences are always scanned.",
            id="toml",
        ),
        pytest.param(
            ["TOML"],
            'bump.documentation.command_languages[0] must not be "toml"; '
            "TOML fences are always scanned.",
            id="toml-uppercase",
        ),
        pytest.param(
            [1],
            "bump.documentation.command_languages[0] must be a string; received int.",
            id="non-string-entry",
        ),
        pytest.param(
            123,
            "bump.documentation.command_languages must be a string or a "
            "sequence of strings; received int.",
            id="non-sequence",
        ),
    ],
)
def test_documentation_config_rejects_invalid_command_languages(
    value: object, message: str
) -> None:
    """Every rejected shape names its indexed configuration path."""
    with pytest.raises(config_module.ConfigurationError) as excinfo:
        config_module.DocumentationConfig.from_mapping({"command_languages": value})

    assert str(excinfo.value) == message, (
        "the command-language diagnostic must name the offending entry"
    )


def test_documentation_config_command_language_errors(
    snapshot: SnapshotAssertion,
) -> None:
    """Representative command-language errors stay stable and actionable."""
    messages: list[str] = []
    for value in ([""], ["co nsole"], ["a`b"], ["toml"], [1]):
        with pytest.raises(config_module.ConfigurationError) as excinfo:
            config_module.DocumentationConfig.from_mapping({"command_languages": value})
        messages.append(str(excinfo.value))

    assert messages == snapshot, (
        "the command-language diagnostics drifted from their recorded snapshot"
    )
