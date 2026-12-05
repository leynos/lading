"""Unit tests for the deterministic bump commit order."""

import dataclasses as dc
import typing as typ
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import HealthCheck, given

from lading.commands import bump_toml
from lading.commands.bump_plan import WriteCategory, commit_plan
from lading.commands.bump_plan_builder import PlanBuilder
from lading.utils.confinement import ConfinedPath, ConfineOptions, confine_relative_path
from tests.helpers.hypothesis_settings import filesystem_property_settings

if typ.TYPE_CHECKING:
    import pytest


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    return confine_relative_path(
        root,
        relative,
        key="test",
        options=ConfineOptions(may_create=True),
    )


@dc.dataclass(frozen=True, slots=True)
class _WriteCall:
    """One recorded atomic write."""

    path: Path
    content: str


def test_commit_plan_writes_in_deterministic_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commit order is root manifest, members, documentation, then README."""
    root = tmp_path.resolve()
    (root / "crates" / "beta").mkdir(parents=True)
    (root / "crates" / "alpha").mkdir()
    (root / "docs").mkdir()
    writes: list[_WriteCall] = []

    def record(path: Path, content: str) -> None:
        """Record the atomic write without touching the filesystem."""
        writes.append(_WriteCall(path=path, content=content))

    monkeypatch.setattr(bump_toml, "write_atomic_text", record)
    builder = PlanBuilder(root=root)
    builder.propose(
        _confined(root, "crates/beta/Cargo.toml"), "b", WriteCategory.MANIFEST
    )
    builder.propose(_confined(root, "README.md"), "r", WriteCategory.README)
    builder.propose(_confined(root, "Cargo.toml"), "root", WriteCategory.MANIFEST)
    builder.propose(_confined(root, "docs/guide.md"), "d", WriteCategory.DOCUMENTATION)
    builder.propose(
        _confined(root, "crates/alpha/Cargo.toml"), "a", WriteCategory.MANIFEST
    )

    commit_plan(builder.build(target_version="1.2.3", lockfiles=None))

    expected_order = [
        root / "Cargo.toml",
        root / "crates" / "alpha" / "Cargo.toml",
        root / "crates" / "beta" / "Cargo.toml",
        root / "docs" / "guide.md",
        root / "README.md",
    ]
    assert [call.path for call in writes] == expected_order, (
        "commit order must be deterministic across runs"
    )


_EXPECTED_COMMIT_CATEGORIES = [
    WriteCategory.MANIFEST,
    WriteCategory.MANIFEST,
    WriteCategory.DOCUMENTATION,
    WriteCategory.README,
]


@filesystem_property_settings(
    max_examples=20,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    contents=st.lists(
        st.text(alphabet="ab\n", min_size=0, max_size=6),
        min_size=4,
        max_size=4,
    )
)
def test_commit_order_is_root_members_documentation_then_readme(
    tmp_path: Path,
    contents: list[str],
) -> None:
    """The commit order follows the documented category ranking."""
    root_content, member_content, doc_content, readme_content = contents
    root = tmp_path.resolve()
    paths = {
        "Cargo.toml": root_content,
        "crates/alpha/Cargo.toml": member_content,
        "docs/guide.md": doc_content,
    }
    for relative in paths:
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text("initial\n", encoding="utf-8")
    builder = PlanBuilder(root=root)
    builder.propose(
        _confined(root, "docs/guide.md"), doc_content, WriteCategory.DOCUMENTATION
    )
    builder.propose(_confined(root, "Cargo.toml"), root_content, WriteCategory.MANIFEST)
    builder.propose(
        _confined(root, "crates/alpha/README.md"), readme_content, WriteCategory.README
    )
    builder.propose(
        _confined(root, "crates/alpha/Cargo.toml"),
        member_content,
        WriteCategory.MANIFEST,
    )

    plan = builder.build(target_version="1.2.3", lockfiles=None)

    categories = [next(iter(proposal.categories)) for proposal in plan.proposals]
    assert categories == _EXPECTED_COMMIT_CATEGORIES, (
        "commit order must be root manifest, members, documentation, then README"
    )
    assert plan.proposals[0].path.display == "Cargo.toml", (
        "the root manifest must be committed first"
    )
