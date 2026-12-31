"""Behavioural cover for the staged manifest's README path, using real Cargo.

``lading publish`` runs in process against a real Git workspace. Every command
runs for real except the two that would build or contact a registry:
``cargo package`` gains ``--list --offline``, keeping the flags lading chose,
and ``cargo publish`` is recorded as successful.
"""

import dataclasses as dc
import json
import shutil
import typing as typ
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from lading import config as config_module
from lading.commands import publish
from lading.workspace import load_workspace
from tests.helpers.cargo_workspace import (
    create_adopting_workspace,
    run_checked,
    run_command,
)

from .test_common_steps import _FEATURES_DIR

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.runtime import CaptureControls

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(
        shutil.which("cargo") is None or shutil.which("git") is None,
        reason="cargo and git are required for this test",
    ),
]

scenarios(str(_FEATURES_DIR / "publish_staged_readme.feature"))

_SHADOWED_WARNING = "appears to be a path outside of the package"


@dc.dataclass(slots=True)
class _Publication:
    """A workspace, and what publishing it did."""

    root: Path
    build_directory: Path
    package_stderr: list[str] = dc.field(default_factory=list)
    cargo_argvs: list[tuple[str, ...]] = dc.field(default_factory=list)

    @property
    def staging_root(self) -> Path:
        """Where the retained staged copy was written."""
        return self.build_directory / self.root.name

    def run_command(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Run ``command``, standing in for packaging and upload."""
        del controls
        argv = tuple(command)
        if argv[:2] in {("cargo", "package"), ("cargo", "publish")}:
            self.cargo_argvs.append(argv)
        if argv[:2] == ("cargo", "publish"):
            return 0, "", ""
        is_package = argv[:2] == ("cargo", "package")
        if is_package:
            argv = (*argv, "--list", "--offline")
        completed = run_command(argv, cwd or self.root, env)
        if is_package:
            self.package_stderr.append(completed.stderr or "")
        return completed.exit_code, completed.stdout or "", completed.stderr or ""


@given(
    "a committed Cargo workspace with a member that adopted the README",
    target_fixture="publication",
)
def given_adopting_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> _Publication:
    """Create, lock and commit a workspace with one adopting member."""
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setenv("CARGO_NET_OFFLINE", "true")
    root = tmp_path / "workspace"
    create_adopting_workspace(root)
    return _Publication(root=root, build_directory=tmp_path / "build")


@when(
    parsers.parse(
        "the workspace is published as a dry run that {checkout} the Git checkout"
    )
)
def when_published(publication: _Publication, checkout: str) -> None:
    """Publish with a clean-tree requirement, retaining the staged copy."""
    stage_exclude = {"omits": (".git",), "keeps": ()}[checkout]
    publish.run(
        publication.root,
        config_module.LadingConfig(
            publish=config_module.PublishConfig(stage_exclude=stage_exclude),
            preflight=config_module.PreflightConfig(skip=True),
        ),
        load_workspace(publication.root),
        options=publish.PublishOptions(
            allow_dirty=False,
            build_directory=publication.build_directory,
            cleanup=False,
            command_runner=publication.run_command,
        ),
    )


@then(
    parsers.parse(
        'cargo metadata in the staged copy reports readme "{readme}" for "{crate}"'
    )
)
def then_staged_metadata_readme(
    publication: _Publication, readme: str, crate: str
) -> None:
    """Assert what Cargo itself reads from the staged manifest."""
    metadata = json.loads(
        run_checked(
            publication.staging_root,
            "cargo",
            "metadata",
            "--no-deps",
            "--offline",
            "--format-version=1",
        )
    )
    readmes = {package["name"]: package["readme"] for package in metadata["packages"]}
    assert readmes[crate] == readme, readmes


@then("cargo package no longer warns about the adopted README")
def then_package_does_not_warn(publication: _Publication) -> None:
    """Assert the warning the working tree provokes is gone from the copy."""
    source = run_command(
        ("cargo", "package", "--list", "--offline"), publication.root / "adopter"
    )
    assert _SHADOWED_WARNING in source.stderr, source.stderr
    assert len(publication.package_stderr) == 2, publication.package_stderr
    for stderr in publication.package_stderr:
        assert _SHADOWED_WARNING not in stderr, stderr


@then(parsers.parse("Cargo is {told} to accept a dirty staged copy"))
def then_dirty_allowance(publication: _Publication, told: str) -> None:
    """Assert ``--allow-dirty`` on every package and publish invocation."""
    expected = {"told": True, "not told": False}[told]
    phases = {argv[1] for argv in publication.cargo_argvs}
    assert phases == {"package", "publish"}, publication.cargo_argvs
    for argv in publication.cargo_argvs:
        assert ("--allow-dirty" in argv) is expected, publication.cargo_argvs


@then("the working tree is unchanged")
def then_working_tree_unchanged(publication: _Publication) -> None:
    """Assert staging never wrote to the source checkout."""
    status = run_checked(publication.root, "git", "status", "--porcelain")
    assert not status, status
