"""End-to-end bump tests combining documentation exclusions and fence markers.

The scenario selects a README and a documentation tree, excludes an immediate
migration guide, and protects one README fence. A live bump must rewrite the
selected unprotected fences; a dry run must rewrite nothing but report the same
files.
"""

import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading.commands import bump
from tests.helpers.lockfile_stub import install_lockfile_stub
from tests.helpers.workspace_builders import _make_config, _make_workspace

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion


@pytest.fixture(autouse=True)
def stub_lockfiles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install deterministic lockfile doubles for this module."""
    install_lockfile_stub(monkeypatch)


_MARKER = "<!-- lading: no-bump -->"

_README = f"""\
# Migration

{_MARKER}
```toml
[dependencies]
alpha = "0.1.0"
```

```toml
[dependencies]
alpha = "0.1.0"
```
"""

_README_AFTER_BUMP = f"""\
# Migration

{_MARKER}
```toml
[dependencies]
alpha = "0.1.0"
```

```toml
[dependencies]
alpha = "1.2.3"
```
"""

_GUIDE = '# Guide\n\n```toml\n[dependencies]\nalpha = "0.1.0"\n```\n'
_GUIDE_AFTER_BUMP = '# Guide\n\n```toml\n[dependencies]\nalpha = "1.2.3"\n```\n'
_MIGRATION_GUIDE = (
    '# Migration guide\n\n```toml\n[dependencies]\nalpha = "0.1.0"\n```\n'
)

_CRLF_README = (
    "# Migration\r\n\r\n"
    f"{_MARKER}\r\n"
    '```toml\r\n[dependencies]\r\nalpha = "0.1.0"\r\n```\r\n\r\n'
    '```toml\r\n[dependencies]\r\nalpha = "0.1.0"\r\n```\r\n'
)
_CRLF_README_AFTER_BUMP = (
    "# Migration\r\n\r\n"
    f"{_MARKER}\r\n"
    '```toml\r\n[dependencies]\r\nalpha = "0.1.0"\r\n```\r\n\r\n'
    '```toml\r\n[dependencies]\r\nalpha = "1.2.3"\r\n```\r\n'
)


def _write_workspace_documents(root: Path) -> Path:
    """Write the README, guide, and excluded migration guide, returning the docs."""
    (root / "README.md").write_text(_README, encoding="utf-8", newline="\n")
    docs = root / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text(_GUIDE, encoding="utf-8", newline="\n")
    (docs / "v0-1-0-migration-guide.md").write_text(
        _MIGRATION_GUIDE, encoding="utf-8", newline="\n"
    )
    return docs


@pytest.mark.parametrize("dry_run", [False, True], ids=["live", "dry-run"])
def test_bump_applies_exclusions_and_fence_protection(
    tmp_path: Path,
    snapshot: SnapshotAssertion,
    *,
    dry_run: bool,
) -> None:
    """A bump rewrites selected fences, skips the guide, and honours dry runs."""
    workspace = _make_workspace(tmp_path)
    docs = _write_workspace_documents(tmp_path)
    configuration = _make_config(
        documentation_globs=("README.md", "docs/**/*.md"),
        documentation_exclude=("docs/*-migration-guide.md",),
    )
    options = bump.BumpOptions(configuration=configuration, workspace=workspace)
    if dry_run:
        options = dc.replace(options, dry_run=True)

    message = bump.run(tmp_path, "1.2.3", options=options)

    assert message == snapshot, "the bump summary drifted from its recorded snapshot"
    expected_readme = _README if dry_run else _README_AFTER_BUMP
    expected_guide = _GUIDE if dry_run else _GUIDE_AFTER_BUMP
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == expected_readme, (
        "the protected README fence must keep 0.1.0 and the other fence must "
        f"follow the run mode: dry_run={dry_run}"
    )
    assert (docs / "guide.md").read_text(encoding="utf-8") == expected_guide, (
        f"the selected guide text is wrong for dry_run={dry_run}"
    )
    assert (docs / "v0-1-0-migration-guide.md").read_text(
        encoding="utf-8"
    ) == _MIGRATION_GUIDE, "the excluded migration guide must never be rewritten"
    lines = [line.strip() for line in message.splitlines()]
    assert "- README.md (documentation)" in lines, (
        f"the README must be reported as documentation: {message!r}"
    )
    assert "- docs/guide.md (documentation)" in lines, (
        f"the guide must be reported as documentation: {message!r}"
    )
    assert not any("migration-guide" in line for line in lines), (
        f"the excluded guide must not be reported: {message!r}"
    )


def test_protected_fence_survives_crlf_normalization(tmp_path: Path) -> None:
    """A CRLF source is written as LF while keeping the protected fence content."""
    workspace = _make_workspace(tmp_path)
    readme = tmp_path / "README.md"
    readme.write_bytes(_CRLF_README.encode("utf-8"))
    configuration = _make_config(documentation_globs=("README.md",))

    bump.run(
        tmp_path,
        "1.2.3",
        options=bump.BumpOptions(configuration=configuration, workspace=workspace),
    )

    updated = readme.read_bytes().decode("utf-8")
    assert updated == _CRLF_README_AFTER_BUMP.replace("\r\n", "\n"), (
        "the documentation pass normalizes the CRLF source to LF"
    )
    assert "\r" not in updated, "no carriage return may survive the rewrite"
    assert f'{_MARKER}\n```toml\n[dependencies]\nalpha = "0.1.0"\n```' in updated, (
        "the protected fence content must survive the normalization"
    )
