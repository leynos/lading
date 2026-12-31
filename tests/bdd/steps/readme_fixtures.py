"""README files the behavioural metadata fixtures place in a workspace."""

import typing as typ

if typ.TYPE_CHECKING:
    from pathlib import Path


def _write_workspace_readme(
    workspace_directory: Path, content: str = "# Workspace README\n"
) -> Path:
    """Create or overwrite a workspace README for behavioural fixtures."""
    readme_path = workspace_directory / "README.md"
    readme_path.write_text(content, encoding="utf-8")
    return readme_path


def _write_adopted_readme(crate_dir: Path) -> None:
    """Write the README an earlier ``lading bump`` left in an adopting crate.

    ``lading publish`` refuses an adopting crate without one. The content is
    deliberately out of date, so ``lading bump`` still has a copy to rewrite.
    """
    (crate_dir / "README.md").write_text("# Earlier adopted README\n", encoding="utf-8")
