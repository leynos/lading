"""Unit tests for plan-builder proposal composition and read-your-writes."""

import dataclasses as dc
import string
from pathlib import Path

import hypothesis.strategies as st
from hypothesis import HealthCheck, given

from lading.commands.bump_plan import WriteCategory
from lading.commands.bump_plan_builder import PlanBuilder
from lading.utils.confinement import ConfinedPath, ConfineOptions, confine_relative_path
from tests.helpers.hypothesis_settings import filesystem_property_settings


def _confined(root: Path, relative: str) -> ConfinedPath:
    """Return a confined may-create path for ``relative`` beneath ``root``."""
    return confine_relative_path(
        root,
        relative,
        key="test",
        options=ConfineOptions(may_create=True),
    )


def test_plan_builder_composes_repeated_targets(tmp_path: Path) -> None:
    """A path targeted twice yields one write with both categories."""
    document = tmp_path / "README.md"
    document.write_text("initial\n", encoding="utf-8")
    root = tmp_path.resolve()
    path = _confined(root, "README.md")
    builder = PlanBuilder(root=root)

    builder.propose(path, "documentation\n", WriteCategory.DOCUMENTATION)
    builder.propose(path, "readme\n", WriteCategory.README)
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    assert len(plan.proposals) == 1, "repeated targets must compose into one write"
    proposal = plan.proposals[0]
    assert proposal.content == "readme\n", (
        "the later proposal must supply the final content"
    )
    assert proposal.categories == frozenset({
        WriteCategory.DOCUMENTATION,
        WriteCategory.README,
    }), "both stages must remain visible in the change categories"


def test_plan_builder_skips_already_current_content(tmp_path: Path) -> None:
    """Proposing the current on-disk content records no write."""
    (tmp_path / "README.md").write_text("same\n", encoding="utf-8")
    root = tmp_path.resolve()
    builder = PlanBuilder(root=root)

    builder.propose(_confined(root, "README.md"), "same\n", WriteCategory.README)
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    assert not plan.proposals, "an unchanged file must not appear in the plan"


def test_builder_read_honours_earlier_proposals(tmp_path: Path) -> None:
    """A later stage reads the earlier proposed content, not the disk state."""
    (tmp_path / "README.md").write_text("disk\n", encoding="utf-8")
    root = tmp_path.resolve()
    path = _confined(root, "README.md")
    builder = PlanBuilder(root=root)

    builder.propose(path, "proposed\n", WriteCategory.DOCUMENTATION)

    assert builder.read(path) == "proposed\n", (
        "later stages must compose from proposed content"
    )


def test_plan_builder_drops_a_proposal_that_restores_the_original(
    tmp_path: Path,
) -> None:
    """A later stage that restores the disk content removes the proposal."""
    document = tmp_path / "README.md"
    document.write_text("original\n", encoding="utf-8")
    root = tmp_path.resolve()
    path = _confined(root, "README.md")
    builder = PlanBuilder(root=root)

    builder.propose(path, "rewritten\n", WriteCategory.DOCUMENTATION)
    builder.propose(path, "original\n", WriteCategory.README)
    plan = builder.build(target_version="1.2.3", lockfiles=None)

    assert not plan.proposals, (
        "a proposal that restores the original file must not be written"
    )
    assert not builder.has_changes(WriteCategory.DOCUMENTATION), (
        "the restored path must not retain a change category"
    )


_PLAN_COMPONENT = st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=4)
_PLAN_CATEGORY = st.sampled_from(sorted(WriteCategory, key=lambda item: item.name))
_PLAN_CONTENT = st.sampled_from(["initial\n", "", "a", "b\n", "ab"])
_PLAN_PROPOSAL = st.tuples(_PLAN_COMPONENT, _PLAN_CONTENT, _PLAN_CATEGORY)


@dc.dataclass(slots=True)
class _PlanModel:
    """Reference model of the builder's documented composition rules."""

    original: str = "initial\n"
    pending: dict[str, str] = dc.field(default_factory=dict)
    categories: dict[str, set[WriteCategory]] = dc.field(default_factory=dict)

    def propose(self, name: str, content: str, category: WriteCategory) -> None:
        """Apply one proposal exactly as the builder documents it."""
        if name in self.pending:
            if content == self.pending[name]:
                return
            if content == self.original:
                del self.pending[name]
                del self.categories[name]
                return
            self.pending[name] = content
            self.categories[name].add(category)
            return
        if content == self.original:
            return
        self.pending[name] = content
        self.categories[name] = {category}


@filesystem_property_settings(
    max_examples=25,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(proposals=st.lists(_PLAN_PROPOSAL, min_size=1, max_size=8))
def test_plan_builder_matches_the_composition_model(
    tmp_path: Path,
    proposals: list[tuple[str, str, WriteCategory]],
) -> None:
    """The plan agrees with the documented composition model for every sequence."""
    root = tmp_path.resolve()
    for name, _, _ in proposals:
        (root / f"{name}.md").write_text("initial\n", encoding="utf-8")
    builder = PlanBuilder(root=root)
    model = _PlanModel()
    for name, content, category in proposals:
        builder.propose(_confined(root, f"{name}.md"), content, category)
        model.propose(name, content, category)

    plan = builder.build(target_version="1.2.3", lockfiles=None)

    built = {
        proposal.path.display: (proposal.content, proposal.categories)
        for proposal in plan.proposals
    }
    expected = {
        f"{name}.md": (content, frozenset(model.categories[name]))
        for name, content in model.pending.items()
    }
    assert built == expected, (
        "the plan must match the model: last content wins, categories "
        "accumulate, and a restoration removes the write"
    )
    assert len(plan.proposals) == len(built), (
        "each target must appear at most once in the plan"
    )
