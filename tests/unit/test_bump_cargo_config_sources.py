"""Unit tests for Cargo configuration source selection and include traversal."""

from pathlib import Path

import pytest

from lading.commands.bump_cargo_config_includes import included_path
from lading.commands.bump_cargo_config_sources import (
    CargoConfigCandidates,
    cargo_config_candidates,
    config_file,
    load_config,
    select_config,
    source_paths,
)
from lading.utils.confinement import BumpPreflightError


def _candidates(root: Path, home: Path) -> CargoConfigCandidates:
    """Return candidates that probe ``root`` and ``home`` only."""
    system = Path("/etc/cargo")
    return CargoConfigCandidates(workspace=(root,), home=home, system=system)


def _write(path: Path, text: str) -> Path:
    """Write ``text`` to ``path``, creating parents, and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_legacy_config_wins_over_config_toml(tmp_path: Path) -> None:
    """A directory with both spellings selects the extensionless ``config``."""
    directory = tmp_path / ".cargo"
    _write(directory / "config.toml", '[alias]\na = "toml"\n')
    legacy = _write(directory / "config", '[alias]\na = "legacy"\n')

    assert config_file(directory) == legacy, (
        "Cargo prefers the legacy config over config.toml"
    )


def test_config_file_returns_none_when_absent(tmp_path: Path) -> None:
    """A directory without either spelling contributes no file."""
    assert config_file(tmp_path / "empty") is None, (
        "an empty .cargo directory selects no configuration"
    )


def test_a_non_regular_config_is_rejected(tmp_path: Path) -> None:
    """A directory named ``config`` is refused rather than opened."""
    directory = tmp_path / ".cargo"
    (directory / "config").mkdir(parents=True)

    with pytest.raises(BumpPreflightError) as excinfo:
        config_file(directory)

    assert "not a regular file" in str(excinfo.value), (
        "the diagnostic must reject the non-regular configuration"
    )


def test_a_legacy_config_masks_a_config_toml_directory(tmp_path: Path) -> None:
    """A valid legacy ``config`` is selected without examining ``config.toml``."""
    directory = tmp_path / ".cargo"
    legacy = _write(directory / "config", "[alias]\na = 1\n")
    # Cargo ignores config.toml when the legacy file exists, so a directory at
    # that spelling must not be examined or rejected.
    (directory / "config.toml").mkdir()

    assert config_file(directory) == legacy, (
        "selection must stop at the first existing candidate"
    )


def test_ancestors_lay_below_the_workspace_and_home_lowest(tmp_path: Path) -> None:
    """The selection orders home, then ancestors, then the workspace file."""
    root = tmp_path / "outer" / "workspace"
    home = tmp_path / "home"
    root.mkdir(parents=True)
    home_file = _write(home / "config.toml", "[alias]\nh = 1\n")
    ancestor_file = _write(tmp_path / "outer" / ".cargo" / "config.toml", "")
    workspace_file = _write(root / ".cargo" / "config.toml", "")
    # Constrain the chain to the directories this test controls: the real
    # ancestors above tmp_path may carry their own Cargo configuration on some
    # hosts, which would add unrelated sources.
    candidates = CargoConfigCandidates(
        workspace=(root, root.parent), home=home, system=Path("/etc/cargo")
    )

    selection = select_config(candidates, include_home=True)

    assert [source.role for source in selection.sources] == [
        "cargo-home",
        "ancestor",
        "workspace",
    ], "selection must run lowest precedence first"
    assert source_paths(selection.sources) == (
        home_file,
        ancestor_file,
        workspace_file,
    ), "every layered file is selected in Cargo's merge order"


def test_excluding_the_home_skips_the_ambient_cargo_home(tmp_path: Path) -> None:
    """``include_home=False`` never loads the ambient home directory."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    _write(root / ".cargo" / "config.toml", "")
    _write(home / "config.toml", "[alias]\nh = 1\n")

    selection = select_config(_candidates(root, home), include_home=False)

    assert all(source.role != "cargo-home" for source in selection.sources), (
        "the excluded Cargo home must not be loaded"
    )
    assert source_paths(selection.sources) == (root / ".cargo" / "config.toml",), (
        "only the workspace configuration is selected"
    )


def test_an_included_file_precedes_its_includer(tmp_path: Path) -> None:
    """An included file is ranked below the file that includes it."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    included = _write(root / ".cargo" / "extra.toml", "[alias]\nx = 1\n")
    including = _write(root / ".cargo" / "config.toml", 'include = ["extra.toml"]\n')

    selection = select_config(_candidates(root, home), include_home=False)

    assert source_paths(selection.sources) == (included, including), (
        "the include must be listed before the file that pulls it in"
    )


def test_nested_includes_are_traversed(tmp_path: Path) -> None:
    """An include reached through another include is selected."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    second = _write(root / ".cargo" / "second.toml", "")
    _write(root / ".cargo" / "first.toml", 'include = ["second.toml"]\n')
    _write(root / ".cargo" / "config.toml", 'include = ["first.toml"]\n')

    selection = select_config(_candidates(root, home), include_home=False)

    assert second in source_paths(selection.sources), (
        "a nested include must be traversed"
    )


def test_an_absent_optional_include_is_recorded(tmp_path: Path) -> None:
    """A genuinely absent optional include is remembered, not traversed."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    _write(
        root / ".cargo" / "config.toml",
        'include = [{ path = "absent.toml", optional = true }]\n',
    )

    selection = select_config(_candidates(root, home), include_home=False)

    assert selection.absent_optionals == (root / ".cargo" / "absent.toml",), (
        "the absent optional include must be recorded for later rechecks"
    )


def test_a_missing_required_include_is_a_read_failure(tmp_path: Path) -> None:
    """A required include that does not exist is reported."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    _write(root / ".cargo" / "config.toml", 'include = ["absent.toml"]\n')

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(_candidates(root, home), include_home=False)

    assert "cannot read Cargo configuration" in str(excinfo.value), (
        "a missing required include is a standard read failure"
    )


def test_an_include_cycle_is_rejected(tmp_path: Path) -> None:
    """Mutually including files are rejected rather than recursed forever."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    _write(root / ".cargo" / "config.toml", 'include = ["first.toml"]\n')
    _write(root / ".cargo" / "first.toml", 'include = ["config.toml"]\n')

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(_candidates(root, home), include_home=False)

    assert "include cycle" in str(excinfo.value), "the cycle must be reported"


def test_a_repeated_include_within_a_layer_is_rejected(tmp_path: Path) -> None:
    """A duplicate or diamond include is an error, matching Cargo."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    _write(root / ".cargo" / "config.toml", 'include = ["a.toml", "b.toml"]\n')
    _write(root / ".cargo" / "a.toml", 'include = ["shared.toml"]\n')
    _write(root / ".cargo" / "b.toml", 'include = ["shared.toml"]\n')
    _write(root / ".cargo" / "shared.toml", "")

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(_candidates(root, home), include_home=False)

    assert "repeated within its layer" in str(excinfo.value), (
        "a diamond include must be reported"
    )


@pytest.mark.parametrize(
    ("directive", "expected"),
    [
        pytest.param('include = "x.toml"\n', "array of paths or tables", id="string"),
        pytest.param(
            "include = [{ optional = true }]\n",
            "must name a string path",
            id="no-path",
        ),
        pytest.param(
            'include = [{ path = "x.toml", optional = "y" }]\n',
            "optional must be a boolean",
            id="non-bool-optional",
        ),
        pytest.param('include = ["x.conf"]\n', "must name a .toml file", id="non-toml"),
    ],
)
def test_malformed_include_directives_are_rejected(
    tmp_path: Path, directive: str, expected: str
) -> None:
    """A malformed include directive is a preflight error."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    _write(root / ".cargo" / "config.toml", directive)

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(_candidates(root, home), include_home=False)

    assert expected in str(excinfo.value), (
        "the diagnostic must explain the malformed directive"
    )


def test_include_paths_are_normalised_before_probing(tmp_path: Path) -> None:
    """``missing/../extra.toml`` resolves to the file Cargo loads."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    redirect = _write(root / ".cargo" / "extra.toml", "")
    config = _write(
        root / ".cargo" / "config.toml",
        'include = [{ path = "missing/../extra.toml", optional = true }]\n',
    )

    assert included_path(load_config(config), config) == (redirect,), (
        "the normalized include target must be resolved and returned"
    )


def test_a_non_regular_include_is_rejected(tmp_path: Path) -> None:
    """A directory include target is refused rather than opened."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    (root / ".cargo" / "sub.toml").mkdir(parents=True)
    config = _write(root / ".cargo" / "config.toml", 'include = ["sub.toml"]\n')

    with pytest.raises(BumpPreflightError) as excinfo:
        included_path(load_config(config), config)

    assert "not a regular file" in str(excinfo.value), (
        "the non-regular include must be rejected"
    )


def test_cargo_home_resolves_relative_and_default(tmp_path: Path) -> None:
    """A relative CARGO_HOME joins the root; an unset one falls back to HOME."""
    root = tmp_path / "workspace"
    root.mkdir()

    relative = cargo_config_candidates(root, {"CARGO_HOME": "vendor/cargo"})
    absolute = cargo_config_candidates(root, {"CARGO_HOME": str(tmp_path / "home")})
    default = cargo_config_candidates(root, {})

    assert relative.home == root / "vendor" / "cargo", (
        "a relative CARGO_HOME is joined to the workspace root literally"
    )
    assert absolute.home == tmp_path / "home", "an absolute CARGO_HOME is used"
    assert default.home == Path.home() / ".cargo", (
        "an unset CARGO_HOME falls back to the account's ~/.cargo"
    )


def test_included_path_preserves_declaration_order(tmp_path: Path) -> None:
    """An absent optional include does not reorder later targets."""
    root = tmp_path / "workspace"
    config = _write(
        root / ".cargo" / "config.toml",
        'include = [{ path = "absent.toml", optional = true }, "b.toml"]\n',
    )
    present = _write(root / ".cargo" / "b.toml", "")

    assert included_path(load_config(config), config) == (
        root / ".cargo" / "absent.toml",
        present,
    ), "targets must be returned in declaration order, matching Cargo"


def test_a_deep_include_chain_is_rejected(tmp_path: Path) -> None:
    """A chain deeper than the bound is a preflight error, not a recursion crash."""
    root = tmp_path / "workspace"
    home = tmp_path / "home"
    home.mkdir()
    # Each file includes the next, beyond the depth bound.
    depth = 40
    _write(root / ".cargo" / "config.toml", 'include = ["f1.toml"]\n')
    for index in range(1, depth):
        _write(
            root / ".cargo" / f"f{index}.toml",
            f'include = ["f{index + 1}.toml"]\n',
        )
    _write(root / ".cargo" / f"f{depth}.toml", "")

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(_candidates(root, home), include_home=False)

    assert "deeper than" in str(excinfo.value), (
        "an over-deep include chain must be a preflight error"
    )
