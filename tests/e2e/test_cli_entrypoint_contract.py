"""End-to-end contract for lading's process entry points.

The unit cases call :func:`lading.cli.main` and the Cyclopts app in process.
A user reaches the same code through either ``python -m lading.cli`` or the
installed ``lading`` script, and both hand the return value to
:func:`sys.exit`. These tests pin the half of the boundary a user observes:
a rejected invocation exits non-zero, writes its diagnostic to stderr, and
leaves stdout empty so a pipeline reading it sees nothing that looks like
output.

Cyclopts 4 moved diagnostics from stdout to its error console. Asserting the
process streams here means that change cannot silently turn a machine-read
stdout into an error message.
"""

import subprocess
from pathlib import Path

import pytest

from lading.commands.publish_staging import STAGING_PREFIX
from tests.helpers.cli_diagnostics import normalize_diagnostic, normalize_help_output
from tests.helpers.cli_entrypoints import ENTRY_POINT_KINDS, entry_point_argv

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
_TIMEOUT_SECONDS = 120


@pytest.fixture(params=ENTRY_POINT_KINDS)
def entry_point(request: pytest.FixtureRequest) -> list[str]:
    """Return the argv prefix that starts one supported entry point."""
    return entry_point_argv(request.param)


def _run(
    entry_point_argv: list[str], workspace_root: Path, *arguments: str
) -> subprocess.CompletedProcess[str]:
    """Run one entry point against ``workspace_root`` and capture the result."""
    workspace_root.mkdir(exist_ok=True)
    return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, no shell
        [*entry_point_argv, "--workspace-root", str(workspace_root), *arguments],
        capture_output=True,
        text=True,
        check=False,
        cwd=REPOSITORY_ROOT,
        timeout=_TIMEOUT_SECONDS,
    )


def _assert_rejected(
    result: subprocess.CompletedProcess[str],
    message: str,
    *,
    expected_status: int | None = None,
) -> None:
    """Assert a rejected invocation wrote one diagnostic and no output."""
    if expected_status is None:
        assert result.returncode != 0, "a rejected invocation must exit non-zero"
    else:
        assert result.returncode == expected_status, (
            f"the invocation must exit {expected_status}, got {result.returncode}"
        )
    assert message in normalize_diagnostic(result.stderr), (
        f"the diagnostic must be written to stderr: {result.stderr!r}"
    )
    assert not result.stdout, f"stdout must stay empty: {result.stdout!r}"


def test_an_unknown_subcommand_fails_on_stderr(
    entry_point: list[str], tmp_path: Path
) -> None:
    """Both entry points reject an unknown command without writing stdout."""
    result = _run(entry_point, tmp_path / "workspace", "invalid")

    _assert_rejected(result, "Unknown command")


def test_an_invalid_bump_version_fails_on_stderr(
    entry_point: list[str], tmp_path: Path
) -> None:
    """Both entry points reject an invalid version without writing stdout."""
    result = _run(entry_point, tmp_path / "workspace", "bump", "1.2")

    _assert_rejected(result, "Invalid version argument '1.2'", expected_status=1)


def test_bump_diff_without_dry_run_fails_on_stderr(
    entry_point: list[str], tmp_path: Path
) -> None:
    """Both entry points reject ``--diff`` without ``--dry-run``."""
    workspace = tmp_path / "workspace"
    member = workspace / "crates" / "alpha"
    (member / "src").mkdir(parents=True)
    manifest = workspace / "Cargo.toml"
    original = '[workspace]\nmembers = ["crates/alpha"]\n'
    manifest.write_text(original, encoding="utf-8")
    member_manifest = member / "Cargo.toml"
    member_original = '[package]\nname = "alpha"\nversion = "0.1.0"\n'
    member_manifest.write_text(member_original, encoding="utf-8")
    (member / "src" / "lib.rs").write_text("", encoding="utf-8")

    result = _run(entry_point, workspace, "bump", "1.2.3", "--diff")

    _assert_rejected(result, "--diff requires --dry-run", expected_status=1)
    assert manifest.read_text(encoding="utf-8") == original, (
        "the rejected invocation must not modify the workspace manifest"
    )
    assert member_manifest.read_text(encoding="utf-8") == member_original, (
        "the rejected invocation must not modify the member manifest"
    )


def test_publish_help_describes_each_publication_order(
    entry_point: list[str], tmp_path: Path
) -> None:
    """Both entry points describe the batched and interleaved publish orders.

    The command docstring is the only source of the rendered help, so these
    semantic assertions keep ``publish --help`` aligned with the pipelines in
    ``publish_pipeline``. Rich wraps the description to the terminal width, so
    the phrases are matched after normalization rather than as exact lines.
    """
    result = _run(entry_point, tmp_path / "workspace", "publish", "--help")

    assert result.returncode == 0, f"publish --help failed: {result.stderr}"
    assert result.stdout, "publish --help must write its help to stdout"
    # ``python -m lading.cli`` emits Python's runpy re-import warning because
    # ``lading`` re-exports ``cli``; it is not a lading diagnostic, so only a
    # rendered error panel or ANSI escapes would violate the stream contract.
    assert "╭" not in result.stderr, (
        f"publish --help must not render an error panel: {result.stderr!r}"
    )
    assert "\x1b" not in result.stderr, (
        f"publish --help must not colour its diagnostics: {result.stderr!r}"
    )

    help_text = normalize_help_output(result.stdout)
    expected_phrases = (
        (
            "packages every publishable crate, then runs cargo publish --dry-run "
            "for each crate"
        ),
        "packages and publishes each crate in turn before the next crate is packaged",
        (
            "publication of an earlier crate is attempted before a later "
            "dependant is packaged"
        ),
        "publish.order when present, and the workspace dependency graph otherwise",
        "no separate registry wait",
    )
    missing = [phrase for phrase in expected_phrases if phrase not in help_text]
    assert not missing, (
        f"publish --help is missing publication-order phrases: {missing}"
    )
    assert "and then executes cargo publish" not in help_text, (
        "the help must not describe only the batched dry-run pipeline"
    )


def _staging_tree(location: Path) -> Path:
    """Create one leftover staging tree for ``lading clean`` to report."""
    tree = location / f"{STAGING_PREFIX}summary"
    tree.mkdir(parents=True)
    (tree / "Cargo.toml").write_bytes(b"x" * 64)
    return tree


def test_a_successful_summary_is_printed_once_and_unwrapped(
    entry_point: list[str], tmp_path: Path
) -> None:
    """Both entry points print the whole summary once, byte for byte.

    The staging location is deliberately wider than a narrow terminal. If the
    summary were rendered through Rich, it would be wrapped at the terminal
    width and carry ANSI escapes; comparing the exact bytes proves it is
    printed once, unwrapped, and free of escape sequences.
    """
    location = tmp_path / ("long-location-segment-" * 8)
    tree = _staging_tree(location)

    result = _run(
        entry_point,
        tmp_path / "workspace",
        "clean",
        "--location",
        str(location),
    )

    assert result.returncode == 0, f"the report failed: {result.stderr}"
    # ``python -m lading.cli`` emits Python's runpy re-import warning because
    # ``lading`` re-exports ``cli``; it is not a lading diagnostic, so only a
    # rendered error panel or ANSI escapes would violate the stream contract.
    assert "╭" not in result.stderr, (
        f"a successful run must not render a Cyclopts error panel: {result.stderr!r}"
    )
    assert "\x1b" not in result.stderr, (
        f"a successful run must not colour its diagnostics: {result.stderr!r}"
    )
    expected = (
        f"Found 1 staging directory under {location}, 64 B\n"
        f"  {tree.name}  64 B\n"
        "Pass --remove to delete them.\n"
    )
    assert result.stdout == expected, (
        f"stdout must be the summary exactly once: {result.stdout!r}"
    )
