"""Run the checked-in GitHub release-creation step against stand-ins."""

import json
import os
import subprocess
from pathlib import Path

from tests.workflow_contracts.step_harness import (
    REPOSITORY_ROOT,
    WorkflowStep,
    _find_step,
    _run_step,
)

RELEASE_WORKFLOW = REPOSITORY_ROOT / ".github/workflows/release.yml"
CREATE_RELEASE_STEP = "Create or refresh GitHub release"
NOTES_DIRECTORY = ".github/release-notes"


def _release_create_step() -> WorkflowStep:
    """Return the checked-in create-or-refresh run step."""
    return _find_step(RELEASE_WORKFLOW, CREATE_RELEASE_STEP, job="release")


def _install_scripted_gh(directory: Path) -> Path:
    """Install a gh stand-in that records calls and scripts view and edit."""
    binary = directory / "bin"
    binary.mkdir(exist_ok=True)
    record = directory / "gh-calls.json"
    gh = binary / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, pathlib, sys\n"
        "record = pathlib.Path(os.environ['COMMAND_RECORD'])\n"
        "argv = sys.argv[1:]\n"
        "with record.open('a', encoding='utf-8') as stream:\n"
        "    stream.write(json.dumps(argv) + '\\n')\n"
        "command = argv[:2]\n"
        "if command == ['release', 'view']:\n"
        "    error = os.environ.get('GH_VIEW_ERROR', '')\n"
        "    if error:\n"
        "        sys.stderr.write(error)\n"
        "    raise SystemExit(int(os.environ.get('GH_VIEW_STATUS', '0')))\n"
        "if command == ['release', 'edit']:\n"
        "    error = os.environ.get('GH_EDIT_ERROR', '')\n"
        "    if error:\n"
        "        sys.stderr.write(error)\n"
        "    raise SystemExit(int(os.environ.get('GH_EDIT_STATUS', '0')))\n",
        encoding="utf-8",
    )
    gh.chmod(0o755)
    return record


def _write_notes(directory: Path, tag: str) -> Path:
    """Write a checked-in release-notes file into the scratch checkout."""
    notes = directory / NOTES_DIRECTORY / f"{tag}.md"
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text("Checked-in release notes.\n", encoding="utf-8")
    return notes


def _run_create_step(
    directory: Path, *, tag: str, **overrides: str
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    """Run the release step with a scripted gh and return its recorded calls."""
    record = _install_scripted_gh(directory)
    completed = _run_step(
        _release_create_step(),
        directory,
        env={
            "PATH": f"{directory / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "COMMAND_RECORD": str(record),
            "TAG": tag,
            **overrides,
        },
    )
    calls = [
        json.loads(line)
        for line in record.read_text(encoding="utf-8").splitlines()
        if line
    ]
    return completed, calls


def test_release_creation_is_skipped_when_the_tag_exists(tmp_path: Path) -> None:
    """An existing release without notes is reused without a mutation."""
    completed, calls = _run_create_step(tmp_path, tag="v1.0.0")

    assert completed.returncode == 0, completed.stderr
    assert calls == [["release", "view", "v1.0.0"]], (
        "an existing release should only be inspected"
    )


def test_new_release_without_notes_uses_generated_notes(tmp_path: Path) -> None:
    """A new release without checked-in notes keeps the generated draft."""
    completed, calls = _run_create_step(
        tmp_path,
        tag="v1.0.0",
        GH_VIEW_STATUS="1",
        GH_VIEW_ERROR="release not found",
    )

    assert completed.returncode == 0, completed.stderr
    assert len(calls) == 2, "a missing release should be inspected, then created"
    assert calls[0] == ["release", "view", "v1.0.0"], (
        "the release should be inspected first"
    )
    assert calls[1][:3] == ["release", "create", "v1.0.0"], (
        "the missing release should be created"
    )
    assert calls[1][3:] == ["--draft", "--generate-notes"], (
        "a new release without notes should be created from generated notes"
    )


def test_new_release_uses_checked_in_notes(tmp_path: Path) -> None:
    """A new release with checked-in notes uses that file instead."""
    _write_notes(tmp_path, "v0.4.0")
    completed, calls = _run_create_step(
        tmp_path,
        tag="v0.4.0",
        GH_VIEW_STATUS="1",
        GH_VIEW_ERROR="release not found",
    )

    assert completed.returncode == 0, completed.stderr
    assert len(calls) == 2, "a missing release should be inspected, then created"
    assert calls[0] == ["release", "view", "v0.4.0"], (
        "the release should be inspected first"
    )
    assert calls[1][:3] == ["release", "create", "v0.4.0"], (
        "the missing release should be created"
    )
    assert calls[1][3:] == [
        "--draft",
        "--notes-file",
        f"{NOTES_DIRECTORY}/v0.4.0.md",
    ], "a new release with checked-in notes should use them"


def test_existing_release_notes_are_refreshed(tmp_path: Path) -> None:
    """An existing release has its notes replaced by the checked-in file."""
    _write_notes(tmp_path, "v0.4.0")
    completed, calls = _run_create_step(tmp_path, tag="v0.4.0")

    assert completed.returncode == 0, completed.stderr
    assert len(calls) == 2, "an existing release should be inspected, then refreshed"
    assert calls[0] == ["release", "view", "v0.4.0"], (
        "the release should be inspected first"
    )
    assert calls[1][:3] == ["release", "edit", "v0.4.0"], (
        "the existing release should have its notes refreshed"
    )
    assert calls[1][3:] == [
        "--notes-file",
        f"{NOTES_DIRECTORY}/v0.4.0.md",
    ], "an existing release should have its notes refreshed from the checked-in file"


def test_release_creation_fails_on_other_inspection_errors(tmp_path: Path) -> None:
    """An API failure is propagated instead of being misread as a missing tag."""
    completed, calls = _run_create_step(
        tmp_path,
        tag="v1.0.0",
        GH_VIEW_STATUS="1",
        GH_VIEW_ERROR="HTTP 503",
    )

    assert completed.returncode == 1, "an unexpected gh error should fail the step"
    assert "HTTP 503" in completed.stderr, "the original gh error should be preserved"
    assert calls == [["release", "view", "v1.0.0"]], "no create should follow"


def test_failed_note_refresh_fails_the_step(tmp_path: Path) -> None:
    """A refused note refresh fails the release job rather than continuing."""
    _write_notes(tmp_path, "v0.4.0")
    completed, calls = _run_create_step(
        tmp_path,
        tag="v0.4.0",
        GH_EDIT_STATUS="1",
        GH_EDIT_ERROR="HTTP 403",
    )

    assert completed.returncode == 1, "a refused note refresh must fail the step"
    assert "HTTP 403" in completed.stderr, "the original edit error should be preserved"
    assert calls[-1][:3] == ["release", "edit", "v0.4.0"], (
        "the edit should be attempted"
    )
