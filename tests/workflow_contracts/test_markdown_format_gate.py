"""Contract tests for CI's Markdown formatting gate.

The ticket behind this contract assumed Markdown formatting was ungated. It is
not: CI's ``lint-test`` job runs ``make check-fmt``, which re-runs the
``mdtablefix`` wrapper over every selected file and fails on any drift. These
tests hold that wiring in place, so a later edit cannot drop the step or quietly
turn the check into a rewrite.

The second half inspects the recipe itself with ``make -n``: the check must
invoke the mdtablefix wrapper in ``check`` mode with the five formatting rules,
and must never carry ``--in-place``, which would rewrite the tree instead of
reporting drift.
"""

import os
import shutil
import subprocess
import sys
import typing as typ
from pathlib import Path

import pytest

from tests.workflow_contracts.strict_workflow_loader import _load as _load_yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml"
WRAPPER_PATH = REPOSITORY_ROOT / "scripts" / "format_markdown.py"

MAKE_BINARY = shutil.which("make")

#: The four formatter rules ``make fmt`` and ``make check-fmt`` share.
FORMATTER_RULES = ("--wrap", "--renumber", "--breaks", "--ellipsis", "--fences")
#: Variables a parent Make or caller could set to change the rendered recipe.
_MAKE_STATE = frozenset({"MAKEFLAGS", "MFLAGS", "GNUMAKEFLAGS", "MAKELEVEL"})


def _load_workflow() -> dict[str, object]:
    """Return the decoded CI workflow with its ``on:`` key restored.

    PyYAML reads a bare ``on`` as the boolean ``True``, so it is moved back
    before any caller looks for a trigger that would otherwise appear absent.
    The strict loader refuses a key declared twice, which PyYAML would
    otherwise resolve silently to whichever came second.

    Returns
    -------
    dict[str, object]
        The decoded workflow document.
    """
    document = typ.cast(
        "dict[object, object]",
        _load_yaml(CI_WORKFLOW_PATH.read_text(encoding="utf-8")),
    )
    return {
        ("on" if key is True else str(key)): value for key, value in document.items()
    }


def _job(workflow: dict[str, object], name: str) -> dict[str, object]:
    """Return a named job, failing the test when it is missing.

    Returns
    -------
    dict[str, object]
        The job mapping.
    """
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "ci.yml must declare a jobs mapping"
    job = typ.cast("dict[str, object]", jobs).get(name)
    assert isinstance(job, dict), f"ci.yml must declare the {name} job"
    return typ.cast("dict[str, object]", job)


def _steps(job: dict[str, object]) -> list[dict[str, object]]:
    """Return the job's step mappings.

    Returns
    -------
    list[dict[str, object]]
        Each step that is a mapping, in order.
    """
    steps = job.get("steps")
    assert isinstance(steps, list), "the CI job must declare steps"
    return [
        typ.cast("dict[str, object]", step)
        for step in typ.cast("list[object]", steps)
        if isinstance(step, dict)
    ]


def _run_commands(job: dict[str, object]) -> list[str]:
    """Return every ``run:`` command in a job's steps, in order.

    Returns
    -------
    list[str]
        The shell commands, with surrounding whitespace removed.
    """
    commands: list[str] = []
    for step in _steps(job):
        run = step.get("run")
        if isinstance(run, str):
            commands.append(run.strip())
    return commands


def _rendered_check_fmt() -> str:
    """Return the command ``make -n check-fmt`` would run.

    ``make -n`` prints the recipe without executing it, so the assertion reads
    the live expansion rather than a copy of the recipe in this module.

    Returns
    -------
    str
        The rendered commands, newline-joined.
    """
    assert MAKE_BINARY is not None, "make executable not found on PATH"
    environment = {
        name: value for name, value in os.environ.items() if name not in _MAKE_STATE
    }
    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [
            MAKE_BINARY,
            "-C",
            str(REPOSITORY_ROOT),
            "-n",
            "check-fmt",
        ],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
        timeout=120,
    )
    assert completed.returncode == 0, (
        f"make -n check-fmt failed:\n{completed.stdout}{completed.stderr}"
    )
    return completed.stdout


def _formatter_command(rendered: str) -> str:
    """Return the one rendered line that runs the Markdown wrapper.

    The wrapper is the only consumer invoked through ``uv run --script``; the
    Ruff line also names ``scripts/format_markdown.py``, as a Python file it is
    checking, which is why the marker is ``--script`` and not the path alone.

    Returns
    -------
    str
        The rendered wrapper invocation.
    """
    commands = [
        line
        for line in rendered.splitlines()
        if "--script" in line and "format_markdown" in line
    ]
    assert len(commands) == 1, (
        "check-fmt must run scripts/format_markdown.py through `uv run "
        "--script` exactly once:\n" + rendered
    )
    return commands[0]


def test_ci_lint_test_runs_the_markdown_formatting_check() -> None:
    """CI gates Markdown formatting through ``make check-fmt``."""
    commands = _run_commands(_job(_load_workflow(), "lint-test"))

    assert "make check-fmt" in commands, (
        "the lint-test job must run `make check-fmt`; without it, formatter "
        "drift reaches the branch unchallenged"
    )


def test_the_check_step_cannot_be_neutralised() -> None:
    """A gating step must not be made non-blocking or conditional.

    ``continue-on-error: true`` or an ``if:`` on the step, or the same key on
    the job, leaves the ``run: make check-fmt`` text in place while the step
    stops failing the build.
    """
    job = _job(_load_workflow(), "lint-test")
    checks = [step for step in _steps(job) if step.get("run") == "make check-fmt"]
    assert checks, "the lint-test job must declare a `make check-fmt` step"

    for step in (*checks, job):
        assert step.get("continue-on-error") is not True, (
            "the formatting check must not be continue-on-error"
        )
        assert "if" not in step, (
            "the formatting check must not be conditional; a gate that can be "
            "skipped is not a gate"
        )


def test_the_check_runs_the_formatter_in_check_mode() -> None:
    """The gate reports drift rather than rewriting it."""
    command = _formatter_command(_rendered_check_fmt())

    assert "--mode check" in command, (
        f"the check must run the wrapper in check mode, not rewrite: {command}"
    )


def test_the_check_passes_every_formatting_rule() -> None:
    """The gate uses the same rules as ``make fmt``, so their outputs agree."""
    command = _formatter_command(_rendered_check_fmt())

    missing = [rule for rule in FORMATTER_RULES if rule not in command]
    assert not missing, (
        f"check-fmt must pass the formatting rules that make fmt uses; "
        f"missing {missing}: {command}"
    )


def test_the_check_never_rewrites_in_place() -> None:
    """``--in-place`` would turn the gate into an edit and hide the drift."""
    command = _formatter_command(_rendered_check_fmt())

    assert "--in-place" not in command, (
        f"check-fmt must not rewrite files in place: {command}"
    )


def test_the_check_drives_the_pinned_formatter() -> None:
    """The gate runs the wrapper against ``mdtablefix``, not another tool."""
    assert "--formatter mdtablefix" in _rendered_check_fmt(), (
        "check-fmt must drive the pinned mdtablefix formatter"
    )


@pytest.mark.skipif(
    shutil.which("mdtablefix") is None or shutil.which("git") is None,
    reason="the selection proof needs the real formatter and Git",
)
def test_the_check_formats_tracked_and_untracked_markdown(tmp_path: Path) -> None:
    """Both populations reach the formatter, through its own selection.

    A wrapper change that dropped ``--include-untracked`` would leave a
    name-only assertion passing, so this drives the wrapper against the real
    formatter in a real repository and reads which files it reported.
    """
    git = shutil.which("git")
    assert git is not None, "git executable not found on PATH"
    git = str(git)
    long_line = "word " * 40
    (tmp_path / "committed.md").write_text(f"# C\n\n{long_line}\n", encoding="utf-8")
    (tmp_path / "pending.md").write_text(f"# P\n\n{long_line}\n", encoding="utf-8")
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [git, "init", "-q"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=60,
    )
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [git, "add", "committed.md"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=60,
    )

    completed = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv
        [
            sys.executable,
            str(WRAPPER_PATH),
            "--mode",
            "check",
            "--formatter",
            "mdtablefix",
            "--",
            "--wrap",
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert completed.returncode != 0, "both files drift, so the check must fail"
    reported = completed.stdout + completed.stderr
    # Distinct, non-nesting names: neither assertion can pass on the other's
    # file, so dropping one population fails its own check and no other.
    assert "committed.md" in reported, f"the tracked file must be selected: {reported}"
    assert "pending.md" in reported, f"the untracked file must be selected: {reported}"
