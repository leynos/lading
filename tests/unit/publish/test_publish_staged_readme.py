"""Tests for ``lading.commands.publish_staged_readme``."""

import dataclasses as dc
import pathlib
import tempfile
import typing as typ

import pytest
import tomlkit
from hypothesis import given
from hypothesis import strategies as st

from lading.commands import publish_staged_readme
from lading.commands.publish_manifest import PublishPreparationError
from tests.helpers.hypothesis_settings import filesystem_property_settings

from .staged_readme_fixtures import (
    DOTTED,
    INLINE,
    manifest_text,
    stage_member,
    staged_member,
)

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from .staged_readme_fixtures import StagedMember

    type StageMember = cabc.Callable[..., StagedMember]

__all__ = ["staged_member"]


@pytest.mark.parametrize("readme_line", [DOTTED, INLINE], ids=["dotted", "inline"])
def test_adopting_member_names_its_adopted_readme(
    staged_member: StageMember, readme_line: str
) -> None:
    """Both inheritance spellings become a local path in the staged copy only."""
    plan, crate, staging_root = staged_member(readme_line)
    (staging_root / "alpha" / "README.md").write_text("# alpha\n", encoding="utf-8")

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert rewritten == ("alpha",), "the adopting crate must be reported"
    package = tomlkit.parse(staged_text)["package"].unwrap()
    assert package["readme"] == "README.md", staged_text
    assert package["version"] == {"workspace": True}, staged_text
    assert staged_text.startswith("# keep this comment\n"), staged_text
    source_text = crate.manifest_path.read_text(encoding="utf-8")
    assert source_text == manifest_text(readme_line), "the source must not change"


def test_member_naming_its_own_readme_is_untouched(staged_member: StageMember) -> None:
    """A crate that does not inherit the README keeps its manifest byte for byte."""
    readme_line = 'readme = "OWN.md"'
    plan, _crate, staging_root = staged_member(readme_line, adopts=False)

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert not rewritten, "no crate adopts the README"
    assert staged_text == manifest_text(readme_line), staged_text


def test_missing_adopted_readme_fails_staging(staged_member: StageMember) -> None:
    """Publishing the workspace file instead of a missing copy is refused."""
    plan, _crate, staging_root = staged_member(DOTTED)

    with pytest.raises(PublishPreparationError, match=r"'alpha'.*lading bump"):
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)


def test_manifest_linked_outside_the_copy_is_not_written(
    staged_member: StageMember,
) -> None:
    """A preserved symlink must not carry the rewrite into the working tree."""
    plan, crate, staging_root = staged_member(DOTTED)
    staged_crate = staging_root / "alpha"
    (staged_crate / "README.md").write_text("# alpha\n", encoding="utf-8")
    (staged_crate / "Cargo.toml").unlink()
    (staged_crate / "Cargo.toml").symlink_to(crate.manifest_path)

    with pytest.raises(PublishPreparationError, match="outside the staged workspace"):
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    source_text = crate.manifest_path.read_text(encoding="utf-8")
    assert source_text == manifest_text(DOTTED), "the source must not change"


def test_unpublished_adopter_is_ignored(staged_member: StageMember) -> None:
    """A crate outside the publishable set needs no adopted copy."""
    plan, crate, staging_root = staged_member(DOTTED)
    plan = dc.replace(plan, publishable=(), skipped_manifest=(crate,))

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert not rewritten, "only publishable crates are rewritten"
    assert staged_text == manifest_text(DOTTED), staged_text


def test_readme_named_since_the_plan_is_kept(staged_member: StageMember) -> None:
    """A stale plan must not replace a README the staged manifest now names."""
    plan, _crate, staging_root = staged_member('readme = "OWN.md"')

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert not rewritten, "the manifest no longer inherits the README"
    assert staged_text == manifest_text('readme = "OWN.md"'), staged_text


def test_uninspectable_readme_keeps_the_operating_system_error(
    staged_member: StageMember,
) -> None:
    """A failed inspection is not reported as a missing copy."""
    plan, _crate, staging_root = staged_member(DOTTED)
    readme = staging_root / "alpha" / "README.md"
    readme.symlink_to(readme)

    with pytest.raises(PublishPreparationError, match="Cannot inspect") as caught:
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    assert isinstance(caught.value.__cause__, OSError), caught.value.__cause__


_WORDS = st.text(alphabet="abcxyz 019-_#[]=.", min_size=1, max_size=20)
_KEYS = st.sampled_from(["description", "license", "homepage", "documentation"])
_READMES = st.sampled_from([DOTTED, INLINE, 'readme = "OWN.md"'])


@st.composite
def _manifests(draw: st.DrawFn) -> str:
    """Draw a member manifest varying its tables, spacing, comments and README."""
    equals = draw(st.sampled_from(["=", " = ", "   =  "]))
    extras = draw(st.dictionaries(_KEYS, _WORDS, max_size=4))
    names = draw(st.lists(st.sampled_from(["serde", "tokio"]), unique=True))
    body = [f'{key}{equals}"{value}"' for key, value in extras.items()]
    for comment in draw(st.lists(_WORDS, max_size=2)):
        body.insert(draw(st.integers(0, len(body))), f"# {comment}")
    body.insert(draw(st.integers(0, len(body))), draw(_READMES))
    name_line = f'name = "alpha"  # {draw(_WORDS)}'
    package = [f"# {draw(_WORDS)}", "[package]", name_line, *body, ""]
    dependencies = [f'{name}{equals}"1"  # {draw(_WORDS)}' for name in names]
    table = [f"# {draw(_WORDS)}", "[dependencies]", *dependencies, ""]
    ordered = [table, package] if draw(st.booleans()) else [package, table]
    return "\n".join([*ordered[0], *ordered[1]])


@given(source=_manifests())
@filesystem_property_settings(max_examples=60)
def test_rewrite_changes_only_an_inherited_readme_key(source: str) -> None:
    """Every other key and comment survives, and a second rewrite changes nothing."""
    with tempfile.TemporaryDirectory() as directory:
        plan, crate, staging_root = stage_member(pathlib.Path(directory), DOTTED)
        staged = staging_root / "alpha" / "Cargo.toml"
        staged.write_text(source, encoding="utf-8")
        crate.manifest_path.write_text(source, encoding="utf-8")
        (staging_root / "alpha" / "README.md").write_text("#\n", encoding="utf-8")
        expected = tomlkit.parse(source).unwrap()
        inherits = expected["package"]["readme"] != "OWN.md"
        if inherits:
            expected["package"]["readme"] = "README.md"

        rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)
        first = staged.read_text(encoding="utf-8")
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

        assert rewritten == (("alpha",) if inherits else ()), first
        assert tomlkit.parse(first).unwrap() == expected, first
        kept = [line for line in source.splitlines() if "readme" not in line]
        written = iter(first.splitlines())
        assert all(line in written for line in kept), (
            f"every other line must survive, in order:\n{source}\n---\n{first}"
        )
        assert staged.read_text(encoding="utf-8") == first, "rewrite must be stable"
        assert crate.manifest_path.read_text(encoding="utf-8") == source, (
            "the source must not change"
        )


@pytest.mark.parametrize(
    ("has_git", "rewritten", "expected"),
    [(True, ("alpha",), True), (True, (), False), (False, ("alpha",), False)],
    ids=["rewritten-checkout", "untouched-checkout", "no-checkout"],
)
def test_allow_dirty_is_needed_only_for_a_rewritten_checkout(
    tmp_path: pathlib.Path, rewritten: tuple[str, ...], *, has_git: bool, expected: bool
) -> None:
    """Cargo sees the rewrite as dirt only where the copy kept ``.git``."""
    if has_git:
        (tmp_path / ".git").mkdir()

    needed = publish_staged_readme.requires_allow_dirty(tmp_path, rewritten)

    assert needed is expected, f"{has_git=} {rewritten=} -> {needed=}"
