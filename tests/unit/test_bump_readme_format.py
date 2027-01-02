"""Unit tests for the formatter hook run on adopted workspace READMEs."""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import bump, bump_lockfiles
from lading.commands.bump_readme_format import (
    FORMAT_TIMEOUT_SECONDS,
    ReadmeFormatError,
    ReadmeFormatter,
)
from lading.exceptions import ConfigurationError
from lading.runtime import CaptureControls, CommandSpawnError
from lading.workspace import WorkspaceCrate, WorkspaceGraph

_SOURCE_README = "# Title\n\n[Guide](docs/guide.md)\n"
_ADOPTED = "# Title\n\n[Guide](../../docs/guide.md)\n"
_MARKER = "<!-- formatted -->\n"
_FORMATTED = _ADOPTED + _MARKER
_COMMAND = ("fmt-readme", "--in-place")


@dc.dataclass(slots=True)
class _Formatter:
    """Stand in for the formatter by appending a marker to the given file."""

    exit_code: int = 0
    spawn_failure: bool = False
    calls: list[tuple[str, ...]] = dc.field(default_factory=list)
    cwd: Path | None = None
    controls: CaptureControls | None = None

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the invocation and rewrite the file named last."""
        del env
        self.cwd, self.controls = cwd, controls
        self.calls.append(tuple(command))
        if self.spawn_failure:
            raise CommandSpawnError(command[0], FileNotFoundError("missing"))
        target = Path(command[-1])
        target.write_text(
            target.read_text(encoding="utf-8") + _MARKER, encoding="utf-8"
        )
        return self.exit_code, "", "bad table\n"


@dc.dataclass(frozen=True, slots=True)
class _Workspace:
    """A one-crate workspace whose crate adopts the workspace README."""

    root: Path
    graph: WorkspaceGraph

    @property
    def readme(self) -> Path:
        """The adopting crate's README."""
        return self.root / "crates" / "alpha" / "README.md"

    def bump(
        self, formatter: _Formatter, *, dry_run: bool = False, trusted: bool = True
    ) -> str:
        """Run a bump with the formatter hook configured."""
        configuration = config_module.LadingConfig.from_mapping({
            "bump": {"readme": {"format_command": list(_COMMAND)}}
        })
        return bump.run(
            self.root,
            "1.2.3",
            options=bump.BumpOptions(
                dry_run=dry_run,
                trust_readme_formatter=trusted,
                rebuild_lockfiles=False,
                configuration=configuration,
                workspace=self.graph,
                lockfile_repository=bump_lockfiles.CargoLockfileRepository(
                    runner=formatter
                ),
            ),
        )


def _workspace(root: Path, *, crate_dir: str = "crates/alpha") -> _Workspace:
    """Write a workspace whose only crate lives at ``crate_dir``."""
    root = root.resolve()
    crate_root = root / crate_dir
    crate_root.mkdir(parents=True, exist_ok=True)
    package = '[package]\nname = "alpha"\nversion = "0.1.0"\n'
    if crate_root == root:
        (root / "Cargo.toml").write_text(package, encoding="utf-8")
    else:
        (root / "Cargo.toml").write_text(
            f'[workspace]\nmembers = ["{crate_dir}"]\n', encoding="utf-8"
        )
        (crate_root / "Cargo.toml").write_text(package, encoding="utf-8")
    (root / "README.md").write_text(_SOURCE_README, encoding="utf-8")
    crate = WorkspaceCrate(
        name="alpha",
        version="0.1.0",
        manifest_path=crate_root / "Cargo.toml",
        root_path=crate_root,
        publish=True,
        readme_is_workspace=True,
        dependencies=(),
    )
    return _Workspace(root, WorkspaceGraph(workspace_root=root, crates=(crate,)))


def test_a_formatted_copy_that_is_current_is_skipped(tmp_path: Path) -> None:
    """A copy matching the formatted text is neither written nor reported."""
    workspace = _workspace(tmp_path)
    workspace.readme.write_text(_FORMATTED, encoding="utf-8")
    before = workspace.readme.stat()

    summary = workspace.bump(_Formatter())

    assert "(readme)" not in summary, "a current README must not be reported"
    assert workspace.readme.stat().st_ino == before.st_ino, (
        "an atomic rewrite would replace the file"
    )


def test_a_stale_copy_is_rewritten_in_formatted_form(tmp_path: Path) -> None:
    """A stale copy receives the formatter's output, not the raw rewrite."""
    workspace = _workspace(tmp_path)
    workspace.readme.write_text(_ADOPTED, encoding="utf-8")
    formatter = _Formatter()

    summary = workspace.bump(formatter)

    assert workspace.readme.read_text(encoding="utf-8") == _FORMATTED, (
        "the copy must hold the formatter's output"
    )
    assert "crates/alpha/README.md (readme)" in summary, summary
    (call,) = formatter.calls
    assert call[:-1] == _COMMAND, "the path must follow the configured arguments"
    assert not Path(call[-1]).is_relative_to(workspace.root), (
        "the formatter must work on a temporary copy"
    )
    assert not Path(call[-1]).exists(), "the temporary copy must be removed"


@pytest.mark.parametrize(
    ("formatter", "diagnostic"),
    [
        (_Formatter(exit_code=2), "exit code 2: bad table"),
        (_Formatter(spawn_failure=True), "Failed to execute 'fmt-readme'"),
    ],
    ids=["non-zero-exit", "cannot-spawn"],
)
def test_a_formatter_failure_writes_nothing(
    tmp_path: Path, formatter: _Formatter, diagnostic: str
) -> None:
    """A failing formatter rejects the plan before any file is written."""
    workspace = _workspace(tmp_path)
    workspace.readme.write_text("stale\n", encoding="utf-8")
    manifest = workspace.root / "crates" / "alpha" / "Cargo.toml"
    manifest_before = manifest.read_bytes()

    with pytest.raises(ReadmeFormatError, match=diagnostic):
        workspace.bump(formatter)

    assert workspace.readme.read_text(encoding="utf-8") == "stale\n", (
        "the README must not be written"
    )
    assert manifest.read_bytes() == manifest_before, "no manifest may be written"


def test_a_dry_run_leaves_the_target_untouched(tmp_path: Path) -> None:
    """A dry run reports the formatted change without writing it."""
    workspace = _workspace(tmp_path)
    workspace.readme.write_text("stale\n", encoding="utf-8")

    summary = workspace.bump(_Formatter(), dry_run=True)

    assert "crates/alpha/README.md (readme)" in summary, summary
    assert workspace.readme.read_text(encoding="utf-8") == "stale\n", (
        "a dry run must not write the README"
    )


@pytest.mark.parametrize("dry_run", [False, True], ids=["live", "dry-run"])
def test_an_unapproved_formatter_stops_the_bump(
    tmp_path: Path, *, dry_run: bool
) -> None:
    """Without the operator's flag nothing runs and nothing changes."""
    workspace = _workspace(tmp_path)
    workspace.readme.write_text("stale\n", encoding="utf-8")
    formatter = _Formatter()

    def tree() -> dict[Path, bytes]:
        """Read every file in the workspace."""
        return {p: p.read_bytes() for p in workspace.root.rglob("*") if p.is_file()}

    before = tree()

    with pytest.raises(bump.BumpOptionsError) as excinfo:
        workspace.bump(formatter, dry_run=dry_run, trusted=False)

    message = str(excinfo.value)
    assert " ".join(_COMMAND) in message, "the refusal must name the command"
    assert "--trust-readme-formatter" in message, "the refusal must name the flag"
    assert not formatter.calls, "neither the formatter nor Cargo may run"
    assert tree() == before, "a refused bump must change nothing"


def test_a_root_package_readme_is_not_formatted(tmp_path: Path) -> None:
    """The workspace README is the source, so the hook leaves it alone."""
    workspace = _workspace(tmp_path, crate_dir=".")
    formatter = _Formatter()

    workspace.bump(formatter)

    assert not formatter.calls, "the source README must not be formatted"
    readme = workspace.root / "README.md"
    assert readme.read_text(encoding="utf-8") == _SOURCE_README, (
        "the source README must be unchanged"
    )


def test_format_command_is_absent_by_default() -> None:
    """Without a ``[bump.readme]`` table no formatter is configured."""
    configuration = config_module.LadingConfig.from_mapping({})

    assert not configuration.bump.readme.format_command, "no formatter by default"


@pytest.mark.parametrize(
    "table",
    [
        {"format_command": "mdtablefix --wrap"},
        {"format_command": []},
        {"format_command": [""]},
        {"format_command": ["mdtablefix", 1]},
        {"unknown": True},
    ],
    ids=["string", "empty", "blank-program", "non-string", "unknown-key"],
)
def test_invalid_readme_settings_are_rejected(table: dict[str, typ.Any]) -> None:
    """A setting that cannot name a shell-free command is refused."""
    with pytest.raises(ConfigurationError, match=r"bump\.readme"):
        config_module.LadingConfig.from_mapping({"bump": {"readme": table}})


def test_the_scratch_copy_stays_outside_the_checkout(tmp_path: Path) -> None:
    """``TMPDIR`` inside the checkout must not put the copy there."""
    inside = tmp_path / "workspace" / "tmp"
    inside.mkdir(parents=True)
    formatter = _Formatter()
    readme_formatter = ReadmeFormatter(
        _COMMAND, tmp_path / "workspace", formatter, {"TMPDIR": str(inside)}
    )

    readme_formatter.format(_ADOPTED, crate_name="alpha")

    (command,) = formatter.calls
    candidate = Path(command[-1]).resolve()
    assert not candidate.is_relative_to((tmp_path / "workspace").resolve()), candidate


def test_the_formatter_runs_in_the_workspace_with_a_deadline(tmp_path: Path) -> None:
    """The command runs at the root, quietly, and cannot stall the bump."""
    formatter = _Formatter()
    workspace = _workspace(tmp_path)

    workspace.bump(formatter)

    assert formatter.cwd == workspace.root, "it must run at the workspace root"
    assert formatter.controls is not None, "capture controls must be passed"
    assert formatter.controls.timeout == FORMAT_TIMEOUT_SECONDS, (
        "a formatter that hangs must be stopped"
    )
    assert not formatter.controls.echo_stdout, "its output must not be echoed"
    assert not formatter.controls.echo_stderr, "its errors must not be echoed"


def test_an_active_configuration_is_held_to_the_same_approval(tmp_path: Path) -> None:
    """A caller that passes no configuration is refused all the same."""
    workspace = _workspace(tmp_path)
    formatter = _Formatter()
    configuration = config_module.LadingConfig.from_mapping({
        "bump": {"readme": {"format_command": list(_COMMAND)}}
    })

    def tree() -> dict[Path, bytes]:
        """Read every file in the workspace."""
        return {p: p.read_bytes() for p in workspace.root.rglob("*") if p.is_file()}

    before = tree()
    options = bump.BumpOptions(
        workspace=workspace.graph,
        lockfile_repository=bump_lockfiles.CargoLockfileRepository(runner=formatter),
    )

    with (
        config_module.use_configuration(configuration),
        pytest.raises(bump.BumpOptionsError) as excinfo,
    ):
        bump.run(workspace.root, "1.2.3", options=options)

    message = str(excinfo.value)
    assert " ".join(_COMMAND) in message, "the refusal must name the command"
    assert "--trust-readme-formatter" in message, "the refusal must name the flag"
    assert not formatter.calls, "neither the formatter nor Cargo may run"
    assert tree() == before, "a refused bump must change nothing"
