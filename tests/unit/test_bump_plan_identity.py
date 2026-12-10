"""Unit tests for plan-builder target identity and ambiguity rejection."""

import errno
import os
from pathlib import Path

import pytest

from lading.commands.bump_plan import WriteCategory
from lading.commands.bump_plan_builder import PlanBuilder
from lading.utils.confinement import (
    BumpPreflightError,
    ConfinedPath,
    ConfineOptions,
    confine_relative_path,
)


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    return confine_relative_path(
        root,
        relative,
        key="test",
        options=ConfineOptions(may_create=True),
    )


def test_plan_builder_keys_by_filesystem_identity(tmp_path: Path) -> None:
    """Two names for one file compose as one proposal on any filesystem."""
    root = tmp_path.resolve()
    (root / "README.md").write_text("disk\n", encoding="utf-8")
    path = _confined(root, "README.md")
    try:
        os.link(root / "README.md", root / "readme.md")
    except OSError as exc:  # pragma: no cover - capability
        pytest.skip(f"hard links are unavailable here: {exc}")
    builder = PlanBuilder(root=root)

    builder.propose(path, "proposed\n", WriteCategory.README)

    alias = ConfinedPath(root=root, parts=("readme.md",))
    assert builder.read(alias) == "proposed\n", (
        "an alias of the same file must read the earlier proposal"
    )


def test_distinct_missing_destinations_keep_distinct_identities(
    tmp_path: Path,
) -> None:
    """Two absent READMEs under different parents are separate writes."""
    root = tmp_path.resolve()
    (root / "crates" / "Foo").mkdir(parents=True)
    lower = root / "crates" / "foo"
    try:
        lower.mkdir()
    except FileExistsError:
        pytest.skip("the filesystem is case-insensitive")
    if lower.resolve() == (root / "crates" / "Foo").resolve():
        pytest.skip("the filesystem is case-insensitive")
    builder = PlanBuilder(root=root)

    builder.propose(
        _confined(root, "crates/Foo/README.md"), "upper\n", WriteCategory.README
    )
    builder.propose(
        _confined(root, "crates/foo/README.md"), "lower\n", WriteCategory.README
    )

    plan = builder.build(target_version="1.2.3", lockfiles=None)
    assert [proposal.path.display for proposal in plan.proposals] == [
        "crates/Foo/README.md",
        "crates/foo/README.md",
    ], "distinct missing destinations must remain distinct proposals"


def test_targets_without_an_inode_identity_stay_distinct(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two files reporting inode zero must not share a proposal."""
    root = tmp_path.resolve()
    first = root / "crates" / "alpha" / "Cargo.toml"
    second = root / "crates" / "beta" / "Cargo.toml"
    for path in (first, second):
        path.parent.mkdir(parents=True)
        path.write_text('version = "0.1.0"\n', encoding="utf-8")
    upper = root / "Alpha.md"
    lower = root / "alpha.md"
    upper.write_text("original-upper\n", encoding="utf-8")
    try:
        lower.write_text("original-lower\n", encoding="utf-8")
    except OSError as exc:  # pragma: no cover - a case-insensitive filesystem
        if exc.errno != errno.EEXIST:
            raise
        pytest.skip("the filesystem cannot hold case-only sibling names")
    if lower.samefile(upper):  # pragma: no cover - case-insensitive filesystem
        pytest.skip("the filesystem treats case-only names as one file")
    zero = os.stat_result((0o100644, 0, 7, 1, 0, 0, 0, 0, 0, 0))
    real_stat = Path.stat
    zero_identity = {first, second, upper, lower}

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Report a zero inode for the target files."""
        if self in zero_identity:
            return zero
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fake_stat)
    builder = PlanBuilder(root=root)

    builder.propose(
        _confined(root, "crates/alpha/Cargo.toml"), "alpha\n", WriteCategory.MANIFEST
    )
    builder.propose(
        _confined(root, "crates/beta/Cargo.toml"), "beta\n", WriteCategory.MANIFEST
    )

    plan = builder.build(target_version="1.2.3", lockfiles=None)

    assert [proposal.content for proposal in plan.proposals] == ["alpha\n", "beta\n"], (
        "a zero inode must fall back to the path, keeping both writes distinct"
    )

    builder = PlanBuilder(root=root)
    builder.propose(_confined(root, "Alpha.md"), "upper\n", WriteCategory.MANIFEST)

    with pytest.raises(BumpPreflightError):
        builder.propose(_confined(root, "alpha.md"), "lower\n", WriteCategory.MANIFEST)


def test_absent_case_only_targets_are_rejected_as_ambiguous(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two missing names that differ only in case cannot be told apart."""
    root = tmp_path.resolve()
    monkeypatch.setattr(os.path, "normcase", str.lower)
    builder = PlanBuilder(root=root)
    builder.propose(_confined(root, "README.md"), "upper\n", WriteCategory.README)

    with pytest.raises(BumpPreflightError):
        builder.propose(_confined(root, "readme.md"), "lower\n", WriteCategory.README)


def test_absent_case_only_targets_are_rejected_without_parent_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ambiguity check also covers a parent with no inode identity."""
    root = tmp_path.resolve()
    zero = os.stat_result((0o040755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    real_stat = Path.stat

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Report no inode for the workspace root directory."""
        if self == root:
            return zero
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fake_stat)
    builder = PlanBuilder(root=root)
    builder.propose(_confined(root, "README.md"), "upper\n", WriteCategory.README)

    with pytest.raises(BumpPreflightError):
        builder.propose(_confined(root, "readme.md"), "lower\n", WriteCategory.README)


def test_an_unchanged_case_only_target_still_reports_the_ambiguity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unchanged first proposal must not turn the ambiguity into a KeyError."""
    root = tmp_path.resolve()
    upper = root / "README.md"
    lower = root / "readme.md"
    upper.write_text("same\n", encoding="utf-8")
    try:
        lower.write_text("same\n", encoding="utf-8")
    except OSError as exc:  # pragma: no cover - a case-insensitive filesystem
        if exc.errno != errno.EEXIST:
            raise
        pytest.skip("the filesystem cannot hold case-only sibling names")
    if lower.samefile(upper):  # pragma: no cover - case-insensitive filesystem
        pytest.skip("the filesystem treats case-only names as one file")
    zero = os.stat_result((0o100644, 0, 7, 1, 0, 0, 0, 0, 0, 0))
    real_stat = Path.stat

    def fake_stat(self: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        """Report a zero inode for both case-only targets."""
        if self in {upper, lower}:
            return zero
        return real_stat(self, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", fake_stat)
    builder = PlanBuilder(root=root)
    builder.propose(_confined(root, "README.md"), "same\n", WriteCategory.README)

    with pytest.raises(BumpPreflightError) as excinfo:
        builder.propose(
            _confined(root, "readme.md"), "different\n", WriteCategory.README
        )

    message = str(excinfo.value)
    assert "README.md" in message, "the diagnostic must name the first spelling"
    assert "readme.md" in message, "the diagnostic must name the case-only spelling"
    assert upper.read_text(encoding="utf-8") == "same\n", (
        "the rejection must not modify the existing target"
    )
    assert lower.read_text(encoding="utf-8") == "same\n", (
        "the rejection must not modify the case-only target"
    )
    assert sorted(path.name for path in root.iterdir()) == ["README.md", "readme.md"], (
        "the rejection must not create or remove directory entries"
    )
