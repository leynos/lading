"""Integration tests for command rewriting through :func:`lading.bump.run`.

These tests exercise the real documentation stage: configured globs and
command languages reach the rewriter, the changed file is reported once as
``(documentation)``, and a dry run reports without writing.
"""

import dataclasses as dc
import typing as typ
from pathlib import Path

from lading.commands import bump
from tests.helpers.workspace_builders import _make_config, _make_workspace

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

_COMMAND_README = (
    "# Sample\n\n"
    "```console\n"
    "$ cargo add alpha@0.1.0\n"
    "$ cargo install alpha --version 0.1.0\n"
    "```\n"
)

_REWRITTEN_COMMAND_README = (
    "# Sample\n\n"
    "```console\n"
    "$ cargo add alpha@1.2.3\n"
    "$ cargo install alpha --version 1.2.3\n"
    "```\n"
)


def _write_readme(tmp_path: Path, content: str) -> Path:
    """Write ``content`` as the workspace README and return its path."""
    readme_path = tmp_path / "README.md"
    readme_path.write_text(content, encoding="utf-8")
    return readme_path


def _run_bump(
    tmp_path: Path,
    *,
    exclude: tuple[str, ...] = (),
    command_languages: tuple[str, ...] = ("console",),
    dry_run: bool = False,
) -> str:
    """Run a bump against a two-crate workspace with a command README."""
    workspace = _make_workspace(tmp_path)
    configuration = _make_config(
        exclude=exclude,
        documentation_globs=("README.md",),
        documentation_command_languages=command_languages,
    )
    options = bump.BumpOptions(
        configuration=configuration,
        workspace=workspace,
        rebuild_lockfiles=False,
    )
    if dry_run:
        options = dc.replace(options, dry_run=True)
    return bump.run(tmp_path, "1.2.3", options=options)


def test_run_rewrites_commands_and_toml_fences(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """A live bump rewrites both fence kinds and reports the file once."""
    readme_path = _write_readme(
        tmp_path,
        _COMMAND_README + '\n```toml\n[dependencies]\nalpha = "0.1.0"\n```\n',
    )

    message = _run_bump(tmp_path)

    assert message == snapshot, "the bump summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == (
        _REWRITTEN_COMMAND_README + '\n```toml\n[dependencies]\nalpha = "1.2.3"\n```\n'
    ), "the command and TOML fences must both carry the target version"
    assert message.count("- README.md (documentation)") == 1, (
        f"the file must be reported once: {message!r}"
    )


def test_dry_run_reports_without_writing(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """A dry run reports the command rewrite and leaves the bytes unchanged."""
    readme_path = _write_readme(tmp_path, _COMMAND_README)

    message = _run_bump(tmp_path, dry_run=True)

    assert message == snapshot, "the dry-run summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == _COMMAND_README, (
        "a dry run must not rewrite the documentation file"
    )
    assert "1 documentation file(s)" in message, (
        f"the dry run must still count the documentation file: {message!r}"
    )
    assert "- README.md (documentation)" in message, (
        f"the dry run must still list the documentation file: {message!r}"
    )


def test_a_repeated_bump_reports_no_documentation_change(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """A second bump to the same version rewrites nothing further."""
    workspace = _make_workspace(tmp_path)
    readme_path = _write_readme(tmp_path, _COMMAND_README)
    configuration = _make_config(
        documentation_globs=("README.md",),
        documentation_command_languages=("console",),
    )
    options = bump.BumpOptions(
        configuration=configuration,
        workspace=workspace,
        rebuild_lockfiles=False,
    )
    _ = bump.run(tmp_path, "1.2.3", options=options)

    message = bump.run(tmp_path, "1.2.3", options=options)

    assert message == snapshot, "the no-change summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == _REWRITTEN_COMMAND_README, (
        "the repeated bump must leave the already-current command unchanged"
    )
    assert "(documentation)" not in message, (
        f"a repeated bump must not list the file as changed: {message!r}"
    )


def test_excluded_crates_keep_their_command_versions(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """An excluded crate is not a rewrite target, even in a command fence."""
    readme_path = _write_readme(tmp_path, _COMMAND_README)

    message = _run_bump(tmp_path, exclude=("alpha",))

    assert message == snapshot, "the excluded-crate summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == _COMMAND_README, (
        "an excluded crate's command must keep its version"
    )
    assert "(documentation)" not in message, (
        f"an untouched file must not be listed as changed: {message!r}"
    )


def test_overlapping_globs_report_a_changed_file_once(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """Two globs that select the same README produce one documentation report."""
    workspace = _make_workspace(tmp_path)
    _write_readme(tmp_path, _COMMAND_README)
    configuration = _make_config(
        documentation_globs=("README.md", "*.md"),
        documentation_command_languages=("console",),
    )

    message = bump.run(
        tmp_path,
        "1.2.3",
        options=bump.BumpOptions(
            configuration=configuration,
            workspace=workspace,
            rebuild_lockfiles=False,
        ),
    )

    assert message == snapshot, "the overlapping-glob summary drifted from its snapshot"
    assert message.count("- README.md (documentation)") == 1, (
        f"the overlapping globs must report the file once: {message!r}"
    )


def test_a_commands_only_file_is_reported(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """A file with no TOML fence is reported when a command changes."""
    readme_path = _write_readme(tmp_path, _COMMAND_README)

    message = _run_bump(tmp_path)

    assert message == snapshot, "the commands-only summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == _REWRITTEN_COMMAND_README, (
        "a file with only command fences must still be rewritten"
    )
    assert "- README.md (documentation)" in message, (
        f"the commands-only file must be reported: {message!r}"
    )


def test_an_unconfigured_language_keeps_the_command(
    tmp_path: Path, snapshot: SnapshotAssertion
) -> None:
    """Opting no language into the command pass preserves existing behaviour."""
    readme_path = _write_readme(
        tmp_path,
        "# Sample\n\n```console\ncargo add alpha@0.1.0\n```\n",
    )

    message = _run_bump(tmp_path, command_languages=())

    assert message == snapshot, "the opt-out summary drifted from its snapshot"
    assert readme_path.read_text(encoding="utf-8") == snapshot(name="readme"), (
        "a command fence must only be scanned when its language is configured"
    )
    assert "(documentation)" not in message, (
        f"an unchanged file must not be listed as changed: {message!r}"
    )
