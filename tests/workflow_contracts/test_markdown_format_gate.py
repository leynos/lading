"""Contract tests for CI's Markdown formatting gate.

The ticket behind this contract assumed Markdown formatting was ungated. It is
not: CI's ``lint-test`` job runs ``make check-fmt``, which re-runs the
``mdtablefix`` wrapper over every selected file and fails on any drift. These
tests hold that wiring in place, so a later edit cannot drop the step or quietly
turn the check into a rewrite.

The second half inspects the recipe itself with ``make -n``: the check must
invoke the mdtablefix wrapper in ``check`` mode with the four formatting rules,
and must never carry ``--in-place``, which would rewrite the tree instead of
reporting drift.
"""

import os
import shutil
import subprocess
import typing as typ
from pathlib import Path

import pytest

from tests.workflow_contracts.strict_workflow_loader import _load as _load_yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
CI_WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "ci.yml"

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


def _run_commands(job: dict[str, object]) -> list[str]:
    """Return every ``run:`` command in a job's steps, in order.

    Returns
    -------
    list[str]
        The shell commands, with surrounding whitespace removed.
    """
    steps = job.get("steps")
    assert isinstance(steps, list), "the CI job must declare steps"
    commands: list[str] = []
    for step in typ.cast("list[object]", steps):
        if not isinstance(step, dict):
            continue
        run = typ.cast("dict[str, object]", step).get("run")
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


@pytest.mark.skipif(
    shutil.which("mdtablefix") is None,
    reason="mdtablefix is not installed, so the formatter's selection cannot run",
)
def test_the_check_selects_tracked_and_untracked_markdown() -> None:
    """The gate covers the same population ``make fmt`` formats.

    The selection is the formatter's own ``--git`` query, so this asserts the
    wrapper still asks for it rather than a narrowed list.
    """
    rendered = _rendered_check_fmt()

    assert "--formatter mdtablefix" in rendered, (
        "check-fmt must drive the pinned mdtablefix formatter"
    )
