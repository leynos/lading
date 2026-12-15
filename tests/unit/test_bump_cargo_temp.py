"""Unit tests for selecting a confined Cargo session's temporary parent."""

import os
from pathlib import Path

import pytest

from lading.commands.bump_cargo_temp import (
    is_within,
    require_outside_workspace,
    select_temp_parent,
)
from lading.utils.confinement import BumpPreflightError


def _root(tmp_path: Path) -> Path:
    """Return a canonical workspace root directory."""
    root = (tmp_path / "workspace").resolve()
    root.mkdir(parents=True)
    return root


def test_select_temp_parent_skips_a_checkout_local_tmpdir(tmp_path: Path) -> None:
    """A TMPDIR inside the workspace is skipped for an external directory."""
    root = _root(tmp_path)
    inside = root / "tmp"
    inside.mkdir()
    external = tmp_path / "external"
    external.mkdir()

    chosen = select_temp_parent(root, {"TMPDIR": str(inside), "TEMP": str(external)})

    assert not is_within(chosen, root), "the chosen parent must be outside the root"
    assert chosen == external.resolve(), (
        "the eligible external TEMP value must be selected"
    )


def test_select_temp_parent_prefers_tmpdir(tmp_path: Path) -> None:
    """An eligible TMPDIR is preferred over the fallback roots."""
    root = _root(tmp_path)
    external = tmp_path / "external"
    external.mkdir()

    assert select_temp_parent(root, {"TMPDIR": str(external)}) == external.resolve(), (
        "an eligible TMPDIR must be selected first"
    )


def test_select_temp_parent_raises_when_none_qualify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a checkout-local candidate refuses the run."""
    root = _root(tmp_path)
    inside = root / "tmp"
    inside.mkdir()
    # Make the POSIX fallbacks and gettempdir ineligible by pointing them at
    # the checkout-local directory too.
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(inside))
    monkeypatch.setattr(
        "lading.commands.bump_cargo_temp._POSIX_FALLBACK_ROOTS", (inside,)
    )

    with pytest.raises(BumpPreflightError) as excinfo:
        select_temp_parent(root, {"TMPDIR": str(inside), "TEMP": "", "TMP": ""})

    assert "no writable temporary directory" in str(excinfo.value), (
        "an exhausted candidate list must be reported"
    )


def test_require_outside_workspace_rejects_an_inside_directory(tmp_path: Path) -> None:
    """A directory inside the checkout is refused."""
    root = _root(tmp_path)
    inside = root / "scratch"
    inside.mkdir()

    with pytest.raises(BumpPreflightError):
        require_outside_workspace(inside, root)


def test_require_outside_workspace_accepts_an_external_directory(
    tmp_path: Path,
) -> None:
    """A directory outside the checkout is accepted."""
    root = _root(tmp_path)
    external = tmp_path / "external"
    external.mkdir()

    require_outside_workspace(external, root)


def test_is_within_matches_identity_and_descendants(tmp_path: Path) -> None:
    """``is_within`` is true for the root and its descendants, false otherwise."""
    root = _root(tmp_path)
    child = root / "child"
    child.mkdir()

    assert is_within(root, root), "the root is within itself"
    assert is_within(child, root), "a descendant is within the root"
    assert not is_within(tmp_path / "other", root), "a sibling is not within the root"
    assert os.path.sep in str(root), "a separator check keeps the platform honest"
