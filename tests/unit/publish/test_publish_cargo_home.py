"""Tests for Cargo home resolution in the publish credential check."""

from pathlib import Path

from lading.commands.publish_credentials import resolve_cargo_home


def test_absolute_cargo_home_is_used_as_is(tmp_path: Path) -> None:
    """An absolute CARGO_HOME is used verbatim and is not flagged."""
    home = tmp_path / "cache" / "cargo"

    resolved, is_relative = resolve_cargo_home({"CARGO_HOME": str(home)}, base=tmp_path)

    assert (resolved, is_relative) == (home, False), (
        "an absolute CARGO_HOME must be used verbatim"
    )


def test_relative_cargo_home_is_resolved_against_the_base(tmp_path: Path) -> None:
    """A relative CARGO_HOME is joined to the base and flagged."""
    resolved, is_relative = resolve_cargo_home(
        {"CARGO_HOME": "cache/cargo"}, base=tmp_path
    )

    assert (resolved, is_relative) == (tmp_path / "cache" / "cargo", True), (
        "a relative CARGO_HOME must resolve against the base and be flagged"
    )


def test_unset_cargo_home_defaults_to_the_home_directory() -> None:
    """An unset or empty CARGO_HOME falls back to the user's .cargo."""
    expected = (Path.home() / ".cargo", False)

    assert resolve_cargo_home({}, base=Path("/workspace")) == expected, (
        "an unset CARGO_HOME must fall back to the home .cargo directory"
    )
    assert resolve_cargo_home({"CARGO_HOME": ""}, base=Path("/workspace")) == (
        expected
    ), "an empty CARGO_HOME must fall back to the home .cargo directory"
