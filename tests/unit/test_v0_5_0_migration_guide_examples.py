"""Contract tests for the marked examples in the 0.5.0 migration guide.

The guide documents two optional controls. Its configuration examples must load
through the real configuration parser, and its before/after fence pair must
demonstrate exactly what the documentation pass does: the unprotected fence
would move to the new version, while the marked fence is preserved.
"""

import re
from pathlib import Path

from tomlkit import parse as parse_toml

from lading import config as config_module
from lading.commands import bump_docs_fences
from tests.helpers.tested_examples import MarkedExample, load_tested_examples

_GUIDE = Path("docs/v0-5-0-migration-guide.md")
_CRATE = "ortho_config"
_TARGET = "0.10.0"
_NO_BUMP = "<!-- lading: no-bump -->"


def _examples() -> dict[str, MarkedExample]:
    """Return every marked example in the guide, requiring all fences marked."""
    return load_tested_examples(_GUIDE)


def _documentation_config(example: MarkedExample) -> config_module.DocumentationConfig:
    """Parse the guide's ``[bump.documentation]`` table example."""
    document = parse_toml(example.body)
    return config_module.DocumentationConfig.from_mapping(
        document["bump"]["documentation"]
    )


def _inner_toml(example: MarkedExample) -> str:
    """Return the TOML fence displayed inside a Markdown example."""
    match = re.search(r"```toml\n(?P<body>.*?)```", example.body, re.DOTALL)
    assert match is not None, "the before example must display a TOML fence"
    return f"```toml\n{match.group('body')}```\n"


def test_every_marked_example_has_content() -> None:
    """Every fence is marked and every marked body is non-empty."""
    examples = _examples()

    assert examples, "the migration guide must carry marked examples"
    for example in examples.values():
        assert example.body.strip(), (
            f"tested-example {example.identifier!r} must have a body"
        )


def test_exclude_configuration_examples_parse() -> None:
    """The before and after tables load through the real configuration parser."""
    examples = _examples()

    before = _documentation_config(examples["migration-docs-exclude-before"])
    after = _documentation_config(examples["migration-docs-exclude-after"])

    assert before.globs == (
        "README.md",
        "docs/guide.md",
        "docs/v0-1-0-migration-guide.md",
    ), "the before example must list documents individually"
    assert not before.exclude, "the before example must not configure exclusions"
    assert after.globs == ("README.md", "docs/**/*.md"), (
        "the after example must select the documentation tree"
    )
    assert after.exclude == ("docs/*-migration-guide.md",), (
        "the after example must subtract immediate migration guides"
    )


def test_marker_examples_demonstrate_protection() -> None:
    """The unprotected fence moves while the marked fence is preserved."""
    examples = _examples()
    before = examples["migration-docs-marker-before"]
    after = examples["migration-docs-marker-after"]

    assert _NO_BUMP not in before.body, (
        "the before example must show the fence without the marker"
    )
    updated, changed = bump_docs_fences.rewrite_markdown_toml_fences(
        _inner_toml(before), {_CRATE}, _TARGET
    )
    assert changed is True, "the displayed unprotected fence must be rewritten"
    assert f'{_CRATE} = "{_TARGET}"' in updated, (
        "the before example must demonstrate the unprotected rewrite"
    )

    assert after.body.startswith(f"{_NO_BUMP}\n"), (
        "the after example must place the marker directly before the fence"
    )
    protected, protected_changed = bump_docs_fences.rewrite_markdown_toml_fences(
        after.body, {_CRATE}, _TARGET
    )
    assert protected_changed is False, "the marked fence must not report a change"
    assert protected == after.body, "the marked fence must be byte-identical"
