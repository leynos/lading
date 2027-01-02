"""End-to-end cover for recording digests and checking them, using real Cargo.

``lading publish`` runs in process against a real Git workspace, and
``cargo package`` builds real archives offline. It runs with ``--no-verify``:
the archive bytes are the same, and the verify builds made each scenario take
minutes on a loaded runner. Only the two things that would
reach a registry are replaced: ``cargo publish --dry-run`` becomes a real
``cargo package`` with the same flags, which writes the archive Cargo would
have uploaded, and crates.io holds no version.
"""

import dataclasses as dc
import hashlib
import shutil
import tempfile
import typing as typ
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from lading import config as config_module
from lading.commands import publish
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_digest_files import load_expected_digests
from lading.commands.publish_errors import ArchiveMismatchError
from lading.workspace import load_workspace
from tests.helpers.cargo_workspace import (
    captured,
    commit_all,
    create_adopting_workspace,
    run_checked,
    run_command,
    warm_cargo_home,
    write_member,
)

from .test_common_steps import _FEATURES_DIR

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.runtime import CaptureControls

pytestmark = [
    # Each scenario spawns several real Cargo processes.
    pytest.mark.timeout(300),
    # pytest-bdd resolves a step's fixtures only when the step runs; asking
    # here warms the Cargo home during setup, outside the timed scenario.
    pytest.mark.usefixtures("cargo_home"),
    pytest.mark.skipif(
        shutil.which("cargo") is None or shutil.which("git") is None,
        reason="cargo and git are required for this test",
    ),
]

scenarios(str(_FEATURES_DIR / "publish_record_digests.feature"))


def _nothing_published(name: str, version: str) -> str | None:
    """Stand in for crates.io, which holds no version of the fixture crates."""
    held: dict[tuple[str, str], str] = {}
    return held.get((name, version))


@dc.dataclass(slots=True)
class _Release:
    """A workspace, its digest file, and how lading is run against it."""

    root: Path
    scratch: Path
    cargo_home: Path
    stage_exclude: tuple[str, ...] = (".git",)
    written: dict[str, str] = dc.field(default_factory=dict)

    @property
    def digests(self) -> Path:
        """The recorded file, outside the checkout as a CI artifact would be."""
        return self.scratch / "digests.txt"

    def run_command(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Run ``command``, packaging in place of a dry-run publish."""
        del controls
        argv = tuple(command)
        if argv[:2] == ("cargo", "publish"):
            return self._dry_run_publish(argv, cwd or self.root, env)
        if argv[:2] == ("cargo", "package"):
            argv = (*argv, "--no-verify")
        completed = run_command(argv, cwd or self.root, env)
        if argv[:2] == ("cargo", "package") and "--target-dir" in argv:
            output = Path(argv[argv.index("--target-dir") + 1])
            self.written.update(
                (archive.name, hashlib.sha256(archive.read_bytes()).hexdigest())
                for archive in (output / "package").glob("*.crate")
            )
        return captured(completed)

    def _dry_run_publish(
        self,
        argv: tuple[str, ...],
        cwd: Path,
        env: cabc.Mapping[str, str] | None,
    ) -> tuple[int, str, str]:
        """Package as ``cargo publish`` would, leaving one fresh archive.

        ``cargo package`` writes both ``package/`` and ``package/tmp-crate/``,
        so it builds into its own directory and only the latter is filled, as
        a real publish leaves it.

        Returns
        -------
        tuple[int, str, str]
            The exit code and captured streams of the packaging run.
        """
        output = Path(argv[argv.index("--target-dir") + 1])
        with tempfile.TemporaryDirectory(dir=self.scratch) as target:
            completed = run_command(
                (
                    "cargo",
                    "package",
                    "--locked",
                    "--registry",
                    "crates-io",
                    "--no-verify",
                    *(arg for arg in argv if arg == "--allow-dirty"),
                    "--target-dir",
                    target,
                ),
                cwd,
                env,
            )
            if completed.exit_code == 0:
                uploaded = output / "package" / "tmp-crate"
                uploaded.mkdir(parents=True, exist_ok=True)
                for archive in (Path(target) / "package").glob("*.crate"):
                    shutil.copy(archive, uploaded / archive.name)
        return captured(completed)

    def publish(self, **options: object) -> str:
        """Run ``lading publish`` as a dry run with ``options``.

        Returns
        -------
        str
            The publish summary.
        """
        base = publish.PublishOptions(
            build_directory=self.scratch / "build",
            command_runner=self.run_command,
            cargo_environment=CargoEnvironment(None, self.cargo_home),
            published_digest_fetcher=_nothing_published,
        )
        return publish.run(
            self.root,
            config_module.LadingConfig(
                publish=config_module.PublishConfig(stage_exclude=self.stage_exclude),
                preflight=config_module.PreflightConfig(skip=True),
            ),
            load_workspace(self.root),
            options=dc.replace(base, **options),
        )


@pytest.fixture(scope="module")
def cargo_home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Provide one private, already initialized Cargo home for the module.

    Returns
    -------
    Path
        The warmed ``CARGO_HOME``.
    """
    home = tmp_path_factory.mktemp("cargo-home")
    warm_cargo_home(home, tmp_path_factory.mktemp("cargo-warm-up"))
    return home


@given(
    "a committed Cargo workspace to record with an adopting and a plain crate",
    target_fixture="release",
)
def given_workspace(
    tmp_path: Path, cargo_home: Path, monkeypatch: pytest.MonkeyPatch
) -> _Release:
    """Create the workspace and keep Cargo offline in the warmed home."""
    monkeypatch.setenv("CARGO_HOME", str(cargo_home))
    monkeypatch.setenv("CARGO_NET_OFFLINE", "true")
    root = tmp_path / "workspace"
    create_adopting_workspace(root)
    return _Release(root=root, scratch=tmp_path, cargo_home=cargo_home)


@given(parsers.parse('a member "{name}" that depends on the unpublished "{sibling}"'))
def given_dependant(release: _Release, name: str, sibling: str) -> None:
    """Add a member that needs a sibling version no registry holds."""
    manifest = release.root / "Cargo.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('"own"]', f'"own", "{name}"]'),
        encoding="utf-8",
    )
    write_member(release.root, name, 'readme = "OWN.md"', "OWN.md")
    with (release.root / name / "Cargo.toml").open("a", encoding="utf-8") as stream:
        stream.write(
            f"[dependencies]\n{sibling} = "
            f'{{ path = "../{sibling}", version = "0.1.0" }}\n'
        )
    run_checked(release.root, "cargo", "generate-lockfile")
    commit_all(release.root, "add a dependant")


@when(
    parsers.parse(
        "the digests are recorded from a stage that {checkout} the Git checkout"
    )
)
def when_recorded(release: _Release, checkout: str) -> None:
    """Record the digests, choosing whether the stage keeps ``.git``."""
    release.stage_exclude = {"omits": (".git",), "keeps": ()}[checkout]
    release.publish(record_digests=release.digests)


@when(parsers.parse('one byte of "{crate}" is changed and committed'))
def when_changed(release: _Release, crate: str) -> None:
    """Add one byte to the crate's source."""
    with (release.root / crate / "src" / "lib.rs").open("ab") as stream:
        stream.write(b"\n")
    commit_all(release.root, "change one byte")


@then("only the adopting crate differs from a plain cargo package")
def then_plain_package_differs(release: _Release) -> None:
    """Show why recording must go through staging."""
    recorded = load_expected_digests(release.digests).digests
    run_checked(
        release.root, "cargo", "package", "--locked", "--workspace", "--no-verify"
    )
    matches = {
        name: hashlib.sha256(
            (release.root / "target" / "package" / name).read_bytes()
        ).hexdigest()
        == digest
        for name, digest in recorded.items()
    }
    # A stage without ``.git`` also lacks the VCS record the checkout embeds.
    expected_own = release.stage_exclude == ()
    assert matches == {
        "adopter-0.1.0.crate": False,
        "own-0.1.0.crate": expected_own,
    }, matches


@then(parsers.parse('a checked publish of the same commit verifies "{a}" and "{b}"'))
def then_check_succeeds(release: _Release, a: str, b: str) -> None:
    """Check the same commit and staging configuration give the same digests."""
    summary = release.publish(expect_digests=release.digests)

    for name in (a, b):
        assert f"- {name} 0.1.0: verified" in summary, summary


@then(parsers.parse('a checked publish fails naming "{crate}"'))
def then_check_fails(release: _Release, crate: str) -> None:
    """Check the changed crate, and only that one, is refused."""
    with pytest.raises(ArchiveMismatchError, match=f"{crate} 0.1.0"):
        release.publish(expect_digests=release.digests)


@then(parsers.parse('the digest file names "{a}", "{b}" and "{c}"'))
def then_file_names(release: _Release, a: str, b: str, c: str) -> None:
    """Check every publishable crate has an entry."""
    recorded = load_expected_digests(release.digests).digests
    assert sorted(recorded) == [f"{name}-0.1.0.crate" for name in (a, b, c)], recorded


@then(parsers.parse('the digest for "{name}" is that of the archive Cargo wrote'))
def then_digest_matches_archive(release: _Release, name: str) -> None:
    """Compare the recorded value with the archive the recording run made."""
    archive = f"{name}-0.1.0.crate"
    recorded = load_expected_digests(release.digests).digests
    assert recorded[archive] == release.written[archive], recorded
