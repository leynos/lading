"""A one-member workspace and its staged copy, for the staged README tests."""

import typing as typ

import msgspec
import pytest

from lading.commands.publish_plan import PublishPlan

from .conftest import make_crate

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from lading.workspace import WorkspaceCrate

    type StagedMember = tuple[PublishPlan, WorkspaceCrate, Path]

DOTTED = "readme.workspace = true"
INLINE = "readme = { workspace = true }"


def manifest_text(readme_line: str) -> str:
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


def stage_member(base: Path, readme_line: str, *, adopts: bool = True) -> StagedMember:
    """Lay out one member in a workspace and in its staged copy under ``base``."""
    root = base / "workspace"
    crate = msgspec.structs.replace(
        make_crate(root, "alpha"), readme_is_workspace=adopts
    )
    staging_root = base / "staged"
    staged_crate = staging_root / "alpha"
    staged_crate.mkdir(parents=True)
    for directory in (crate.root_path, staged_crate):
        (directory / "Cargo.toml").write_text(
            manifest_text(readme_line), encoding="utf-8"
        )
    plan = PublishPlan(
        workspace_root=root,
        publishable=(crate,),
        skipped_manifest=(),
        skipped_configuration=(),
    )
    return plan, crate, staging_root


@pytest.fixture
def staged_member(tmp_path: Path) -> cabc.Callable[..., StagedMember]:
    """Return a factory that stages one member under ``tmp_path``."""

    def _factory(readme_line: str, *, adopts: bool = True) -> StagedMember:
        """Stage one member holding ``readme_line``."""
        return stage_member(tmp_path, readme_line, adopts=adopts)

    return _factory
