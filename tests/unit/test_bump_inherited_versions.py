"""``lading bump`` keeps member versions inherited from the workspace (#468)."""

import typing as typ

import pytest

from lading.commands import bump
from tests.helpers.workspace_builders import (
    _build_workspace_with_internal_deps,
    _CrateSpec,
    _load_version,
    _make_config,
)

if typ.TYPE_CHECKING:
    from pathlib import Path

# The trailing comment belongs to the next table: appending a literal version
# to [package] would displace it.
_INHERITING_MANIFEST = """\
[package]
name = "alpha"
{version_line}
edition = "2021"

# Lints shared across the workspace.
[lints]
workspace = true
"""


@pytest.mark.parametrize(
    "version_line",
    ["version.workspace = true", "version = { workspace = true }"],
    ids=["dotted-key", "inline-table"],
)
@pytest.mark.parametrize("dry_run", [False, True], ids=["live", "dry-run"])
@pytest.mark.parametrize(
    "target_version", ["0.1.0", "1.2.3"], ids=["same-version", "new-version"]
)
def test_bump_leaves_an_inheriting_member_untouched(
    tmp_path: Path,
    version_line: str,
    target_version: str,
    *,
    dry_run: bool,
) -> None:
    """An inheriting manifest keeps its bytes and is not listed as updated."""
    workspace, manifests = _build_workspace_with_internal_deps(
        tmp_path, specs=(_CrateSpec(name="alpha"),)
    )
    original = _INHERITING_MANIFEST.format(version_line=version_line).encode()
    manifests["alpha"].write_bytes(original)

    message = bump.run(
        tmp_path,
        target_version,
        options=bump.BumpOptions(
            configuration=_make_config(),
            workspace=workspace,
            dry_run=dry_run,
            rebuild_lockfiles=False,
        ),
    )

    assert manifests["alpha"].read_bytes() == original, (
        "an inherited version must leave the member manifest byte-for-byte unchanged"
    )
    assert "crates/alpha/Cargo.toml" not in message, (
        f"the summary must not list the inheriting manifest:\n{message}"
    )
    expected_root = "0.1.0" if dry_run else target_version
    assert (
        _load_version(tmp_path / "Cargo.toml", ("workspace", "package"))
        == expected_root
    ), "[workspace.package].version remains the single place the bump writes"
