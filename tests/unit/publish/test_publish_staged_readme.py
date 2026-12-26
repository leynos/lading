"""Tests for ``lading.commands.publish_staged_readme``."""

import typing as typ

import msgspec
import pytest
import tomlkit

from lading.commands import publish_staged_readme
from lading.commands.publish_manifest import PublishPreparationError
from lading.commands.publish_plan import PublishPlan

from .conftest import make_crate

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.workspace import WorkspaceCrate

_DOTTED = "readme.workspace = true"
_INLINE = "readme = { workspace = true }"


def _manifest_text(readme_line: str) -> str:
    """Return a member manifest carrying ``readme_line`` and a later table."""
    return (
        "# keep this comment\n"
        "[package]\n"
        'name = "alpha"\n'
        f"{readme_line}\n"
        "version.workspace = true\n"
        "\n"
        "[dependencies]\n"
    )


def _staged_member(
    tmp_path: Path, readme_line: str, *, adopts: bool = True
) -> tuple[PublishPlan, WorkspaceCrate, Path]:
    """Lay out one member in a workspace and in its staged copy."""
    root = tmp_path / "workspace"
    crate = msgspec.structs.replace(
        make_crate(root, "alpha"), readme_is_workspace=adopts
    )
    staging_root = tmp_path / "staged"
    staged_crate = staging_root / "alpha"
    staged_crate.mkdir(parents=True)
    for directory in (crate.root_path, staged_crate):
        (directory / "Cargo.toml").write_text(
            _manifest_text(readme_line), encoding="utf-8"
        )
    plan = PublishPlan(
        workspace_root=root,
        publishable=(crate,),
        skipped_manifest=(),
        skipped_configuration=(),
    )
    return plan, crate, staging_root


@pytest.mark.parametrize("readme_line", [_DOTTED, _INLINE], ids=["dotted", "inline"])
def test_adopting_member_names_its_adopted_readme(
    tmp_path: Path, readme_line: str
) -> None:
    """Both inheritance spellings become a local path in the staged copy only."""
    plan, crate, staging_root = _staged_member(tmp_path, readme_line)
    (staging_root / "alpha" / "README.md").write_text("# alpha\n", encoding="utf-8")

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert rewritten == ("alpha",), "the adopting crate must be reported"
    package = tomlkit.parse(staged_text)["package"].unwrap()
    assert package["readme"] == "README.md", staged_text
    assert package["version"] == {"workspace": True}, staged_text
    assert staged_text.startswith("# keep this comment\n"), staged_text
    source_text = crate.manifest_path.read_text(encoding="utf-8")
    assert source_text == _manifest_text(readme_line), "the source must not change"


def test_member_naming_its_own_readme_is_untouched(tmp_path: Path) -> None:
    """A crate that does not inherit the README keeps its manifest byte for byte."""
    readme_line = 'readme = "OWN.md"'
    plan, _crate, staging_root = _staged_member(tmp_path, readme_line, adopts=False)

    rewritten = publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    staged_text = (staging_root / "alpha" / "Cargo.toml").read_text(encoding="utf-8")
    assert not rewritten, "no crate adopts the README"
    assert staged_text == _manifest_text(readme_line), staged_text


def test_missing_adopted_readme_fails_staging(tmp_path: Path) -> None:
    """Publishing the workspace file instead of a missing copy is refused."""
    plan, _crate, staging_root = _staged_member(tmp_path, _DOTTED)

    with pytest.raises(PublishPreparationError, match=r"'alpha'.*lading bump"):
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)


def test_manifest_linked_outside_the_copy_is_not_written(tmp_path: Path) -> None:
    """A preserved symlink must not carry the rewrite into the working tree."""
    plan, crate, staging_root = _staged_member(tmp_path, _DOTTED)
    staged_crate = staging_root / "alpha"
    (staged_crate / "README.md").write_text("# alpha\n", encoding="utf-8")
    (staged_crate / "Cargo.toml").unlink()
    (staged_crate / "Cargo.toml").symlink_to(crate.manifest_path)

    with pytest.raises(PublishPreparationError, match="outside the staged workspace"):
        publish_staged_readme.point_at_adopted_readmes(plan, staging_root)

    source_text = crate.manifest_path.read_text(encoding="utf-8")
    assert source_text == _manifest_text(_DOTTED), "the source must not change"


@pytest.mark.parametrize(
    ("has_git", "rewritten", "expected"),
    [(True, ("alpha",), True), (True, (), False), (False, ("alpha",), False)],
    ids=["rewritten-checkout", "untouched-checkout", "no-checkout"],
)
def test_allow_dirty_is_needed_only_for_a_rewritten_checkout(
    tmp_path: Path, rewritten: tuple[str, ...], *, has_git: bool, expected: bool
) -> None:
    """Cargo sees the rewrite as dirt only where the copy kept ``.git``."""
    if has_git:
        (tmp_path / ".git").mkdir()

    needed = publish_staged_readme.requires_allow_dirty(tmp_path, rewritten)

    assert needed is expected, f"{has_git=} {rewritten=} -> {needed=}"
