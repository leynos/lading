"""Property tests for the Cargo include-graph traversal invariants."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given
from hypothesis import strategies as st

from lading.commands.bump_cargo_config_sources import (
    CargoConfigCandidates,
    select_config,
)
from lading.utils.confinement import BumpPreflightError
from tests.helpers.hypothesis_settings import filesystem_property_settings


def _write(directory: Path, name: str, body: str) -> Path:
    """Write ``name`` with ``body`` beneath ``directory`` and return its path."""
    path = directory / name
    path.write_text(body, encoding="utf-8")
    return path


@given(chain=st.lists(st.integers(min_value=0, max_value=5), min_size=1, max_size=8))
@filesystem_property_settings(
    suppress_health_check=(HealthCheck.function_scoped_fixture,)
)
def test_a_linear_chain_lists_each_include_before_its_includer(
    tmp_path: Path, chain: list[int]
) -> None:
    """Every included file precedes the file that includes it, no repeats.

    The Integer values are unused shapes; the property is over the chain
    *length*, so any list drives the same linear graph and exercises ordering
    and uniqueness for each generated size.
    """
    base = Path(tempfile.mkdtemp(dir=tmp_path))
    home = base / "home"
    root = base / "workspace"
    (root / ".cargo").mkdir(parents=True)
    home.mkdir()
    depth = len(chain)
    # config.toml -> f1 -> f2 -> ... -> fN
    _write(root / ".cargo", "config.toml", 'include = ["f1.toml"]\n')
    for index in range(1, depth):
        _write(root / ".cargo", f"f{index}.toml", f'include = ["f{index + 1}.toml"]\n')
    _write(root / ".cargo", f"f{depth}.toml", "")
    candidates = CargoConfigCandidates(
        workspace=(root,), home=home, system=Path("/etc/cargo")
    )

    selection = select_config(candidates, include_home=False)

    ordered = [source.path for source in selection.sources]
    config_dir = root / ".cargo"
    # The exact expected sequence, not merely "config.toml is last": the chain
    # is config.toml -> f1 -> ... -> fN, and each include is appended before
    # the file that names it, so the deepest leaf comes first.
    expected = [config_dir / f"f{index}.toml" for index in range(depth, 0, -1)]
    expected.append(config_dir / "config.toml")
    assert ordered == expected, "every include appears once, in leaf-to-root order"


@given(depth=st.integers(min_value=33, max_value=40))
@filesystem_property_settings(
    suppress_health_check=(HealthCheck.function_scoped_fixture,)
)
def test_a_chain_past_the_depth_bound_is_rejected(tmp_path: Path, depth: int) -> None:
    """Any chain deeper than the bound raises an include error."""
    base = Path(tempfile.mkdtemp(dir=tmp_path))
    home = base / "home"
    root = base / "workspace"
    (root / ".cargo").mkdir(parents=True)
    home.mkdir()
    _write(root / ".cargo", "config.toml", 'include = ["f1.toml"]\n')
    for index in range(1, depth):
        _write(root / ".cargo", f"f{index}.toml", f'include = ["f{index + 1}.toml"]\n')
    _write(root / ".cargo", f"f{depth}.toml", "")
    candidates = CargoConfigCandidates(
        workspace=(root,), home=home, system=Path("/etc/cargo")
    )

    with pytest.raises(BumpPreflightError) as excinfo:
        select_config(candidates, include_home=False)

    assert "deeper than" in str(excinfo.value), "the depth bound must be named"
