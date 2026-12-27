"""End-to-end cover for staged-tree removal when a process is terminated.

A signal handler cannot be verified by describing it. These tests start a real
process, drive lading's own staging, send it a real signal, and then look at
the filesystem, because the defect in issue #269 was precisely that the
cleanup path everyone assumed was running never ran.

The probe enters :func:`publish_staging.staged_workspace` rather than
registering a path by hand, so the order lading itself uses is what is under
test. The copy is held open by a stand-in for :func:`shutil.copytree`, which
is the only way to make the window deterministic: the real copy of a real
workspace finishes in milliseconds here and in minutes in production, and it
is the production shape the signal has to survive.
"""

import asyncio
import os
import signal
import time
from pathlib import Path

import pytest

from tests.helpers import test_commands

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

# Stages a real workspace through lading, marks readiness, and then
# waits to be signalled. `when` decides whether the signal arrives while the
# copy is still running or after the staged tree is complete.
_STAGE_AND_WAIT = """
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, {root!r})

from lading.commands import publish_staging
from lading.commands.publish import PublishOptions
from lading.commands.publish_plan import PublishPlan

workspace_root = Path({workspace_root!r})
build_directory = Path({build_directory!r})
plan = PublishPlan(
    workspace_root=workspace_root,
    publishable=(),
    skipped_manifest=(),
    skipped_configuration=(),
)
options = PublishOptions(build_directory=build_directory, cleanup=True)
{install}

if {during_copy!r}:
    real_copytree = shutil.copytree

    def slow_copytree(*arguments, **keywords):
        '''Start the copy, then hold it open until the signal arrives.'''
        result = real_copytree(*arguments, **keywords)
        Path(sys.argv[-1]).touch()
        time.sleep(60)
        return result

    shutil.copytree = slow_copytree

with publish_staging.staged_workspace(plan, options=options):
    Path(sys.argv[-1]).touch()
    time.sleep(60)
"""


def _workspace(tmp_path: Path) -> Path:
    """Create the smallest tree lading will agree to stage.

    Returns
    -------
    Path
        The workspace root the probe copies.
    """
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    (workspace_root / "Cargo.toml").write_text(
        "[workspace]\nmembers = []\n", encoding="utf-8"
    )
    return workspace_root


async def _terminate_staged(
    tmp_path: Path, *, install: bool, during_copy: bool = False
) -> tuple[Path, int]:
    """Signal the child only once it owns a staged copy and verify its exit."""
    build_directory = tmp_path / "lading-publish-probe"
    source = _STAGE_AND_WAIT.format(
        root=str(REPOSITORY_ROOT),
        workspace_root=str(_workspace(tmp_path)),
        build_directory=str(build_directory),
        during_copy=during_copy,
        install=(
            "publish_staging.install_termination_cleanup()" if install else "pass"
        ),
    )
    # The build directory is supplied, so it belongs to the caller and only
    # the copy inside it is lading's to remove. That copy is what these tests
    # watch.
    staged_copy = build_directory / "workspace"
    async with test_commands.ready_python(
        ("-c", source), ready=tmp_path / "ready", cwd=REPOSITORY_ROOT
    ) as process:
        assert staged_copy.is_dir(), "the probe did not stage anything"
        started = time.monotonic()
        await process.signal(signal.SIGTERM)
        result = await process.wait(timeout=10)
        assert time.monotonic() - started < 10, "the process did not end promptly"
        assert result.exit_code is not None, "missing exit status"
    return staged_copy, result.exit_code


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM is POSIX-only")
def test_sigterm_removes_the_staged_tree(tmp_path: Path) -> None:
    """A terminated publish does not leave its staged copy behind.

    This is the case the previous design could not cover: neither an
    ``atexit`` hook nor a ``finally`` block runs when a process is terminated.
    """
    staged_copy, _ = asyncio.run(_terminate_staged(tmp_path, install=True))
    assert not staged_copy.exists(), f"unexpected staging state at {staged_copy}"


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM is POSIX-only")
def test_sigterm_during_the_copy_removes_the_partial_tree(tmp_path: Path) -> None:
    """The copy is the longest window, so it is the one that must be covered.

    Copying a workspace takes minutes in production. A design that registered
    the cleanup target only once the copy returned would leave the partial
    tree behind for exactly the interruption issue #269 describes, while every
    test that signalled a completed tree still passed.
    """
    staged_copy, _ = asyncio.run(
        _terminate_staged(tmp_path, install=True, during_copy=True)
    )
    assert not staged_copy.exists(), f"unexpected staging state at {staged_copy}"


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM is POSIX-only")
def test_the_tree_survives_without_the_handler(tmp_path: Path) -> None:
    """Without the handler installed the tree is left behind.

    The companion to the test above: it shows the first one is measuring the
    handler rather than something the interpreter would have done anyway.
    """
    staged_copy, _ = asyncio.run(_terminate_staged(tmp_path, install=False))
    assert staged_copy.exists(), f"unexpected staging state at {staged_copy}"


@pytest.mark.skipif(os.name != "posix", reason="SIGTERM is POSIX-only")
def test_termination_still_ends_the_process(tmp_path: Path) -> None:
    """Cleaning up must not swallow the signal.

    A handler that returns normally would leave the process running, turning a
    termination request into a hang.
    """
    _, status = asyncio.run(_terminate_staged(tmp_path, install=True))
    assert status == -signal.SIGTERM, f"unexpected exit {status}"


def test_early_exit_fails_readiness(tmp_path: Path) -> None:
    """An exit before staging must fail even when the child returns zero."""
    with pytest.raises(AssertionError, match="exited before readiness"):
        asyncio.run(_expect_no_readiness(tmp_path, "pass", 30))


@pytest.mark.skipif(os.name != "posix", reason="POSIX process existence check")
def test_readiness_timeout_reaps_the_child(tmp_path: Path) -> None:
    """A missing handshake must leave no running child."""
    source = """
import os, sys, time
from pathlib import Path
Path(sys.argv[-1]).with_name("pid").write_text(str(os.getpid()))
time.sleep(60)
"""
    with pytest.raises(TimeoutError):
        asyncio.run(_expect_no_readiness(tmp_path, source, 2))
    pid = int((tmp_path / "pid").read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def _expect_no_readiness(tmp_path: Path, source: str, timeout: float) -> None:
    """Exercise failed handshakes without creating a staging tree."""
    async with test_commands.ready_python(
        ("-c", source), ready=tmp_path / "ready", timeout=timeout
    ):
        pytest.fail("the probe never announced readiness")
