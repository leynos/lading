"""Unit tests for projecting a bump plan into the change report."""

from pathlib import Path

from lading.commands.bump_plan import WriteCategory, changes_from_plan
from lading.commands.bump_plan_builder import PlanBuilder
from lading.utils.confinement import ConfinedPath, ConfineOptions, confine_relative_path


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    return confine_relative_path(
        root,
        relative,
        key="test",
        options=ConfineOptions(may_create=True),
    )


def test_changes_from_plan_keeps_overlapping_categories(tmp_path: Path) -> None:
    """A path in both documentation and README appears in both report lists."""
    root = tmp_path.resolve()
    (root / "crates" / "alpha").mkdir(parents=True)
    path = _confined(root, "crates/alpha/README.md")
    builder = PlanBuilder(root=root)
    builder.propose(path, "a", WriteCategory.DOCUMENTATION)
    builder.propose(path, "b", WriteCategory.README)
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    changes = changes_from_plan(plan)

    assert changes.documents == (path.path,), (
        "the documentation category must be reported"
    )
    assert changes.transposed_readmes == (path.path,), (
        "the README category must be reported for the same path"
    )


def test_readme_report_order_is_sorted_by_path(tmp_path: Path) -> None:
    """The README report is sorted by path, not by commit rank."""
    root = tmp_path.resolve()
    for relative in ("crates/a", "crates/z"):
        (root / relative).mkdir(parents=True)
    builder = PlanBuilder(root=root)
    builder.propose(
        _confined(root, "crates/z/README.md"), "z\n", WriteCategory.DOCUMENTATION
    )
    builder.propose(
        _confined(root, "crates/z/README.md"), "z adapted\n", WriteCategory.README
    )
    builder.propose(
        _confined(root, "crates/a/README.md"), "a adopted\n", WriteCategory.README
    )
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    changes = changes_from_plan(plan)

    assert [path.as_posix() for path in changes.transposed_readmes] == [
        (root / "crates/a/README.md").as_posix(),
        (root / "crates/z/README.md").as_posix(),
    ], "the README report must be sorted by path"


def _root_first_report(root: Path) -> list[str]:
    """Return the expected root-first lockfile report order."""
    names = ("Cargo.lock", "a/nested/Cargo.lock", "z/Cargo.lock")
    return [(root / name).as_posix() for name in names]


def test_lockfile_report_puts_the_root_first(tmp_path: Path) -> None:
    """The report leads with the root lockfile and sorts nested destinations."""
    root = tmp_path.resolve()
    builder = PlanBuilder(root=root)
    builder.propose(
        _confined(root, "Cargo.toml"),
        'version = "1.2.3"\n',
        WriteCategory.MANIFEST,
    )
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    changes = changes_from_plan(
        plan,
        lockfiles=(
            root / "z" / "Cargo.lock",
            root / "Cargo.lock",
            root / "a" / "nested" / "Cargo.lock",
        ),
    )

    assert [path.as_posix() for path in changes.lockfiles] == _root_first_report(
        root
    ), "the root lockfile must lead the sorted nested report"
