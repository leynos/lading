"""Require the current plan and archives for a digest-checked publish."""

import typing as typ

import msgspec.structs
import pytest

from lading import config, workspace
from lading.commands import publish, publish_preflight
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_errors import ArchiveUnavailableError, ExpectedDigestsError
from lading.commands.publish_planning import PublicationPlanning
from tests.helpers.publish_digests import PLAIN_ARCHIVE, PublishRig

from .conftest import make_workspace

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path


def test_post_preflight_plan_must_still_match_the_expected_versions(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse a version that changed during pre-flight before staging begins."""
    initial = digest_rig.workspace()
    updated = msgspec.structs.replace(
        initial,
        crates=(
            msgspec.structs.replace(initial.crates[0], version="0.2.0"),
            *initial.crates[1:],
        ),
    )
    monkeypatch.setattr(publish_preflight, "_run_preflight_checks", lambda *_: None)
    monkeypatch.setattr("lading.workspace.load_workspace", lambda *_a, **_k: updated)
    options = publish.PublishOptions(
        build_directory=digest_rig.build_directory,
        expect_digests=digest_rig.digests_file(),
        cargo_environment=CargoEnvironment(None, None),
        command_runner=digest_rig.cargo,
        published_digest_fetcher=digest_rig.registry,
    )

    with pytest.raises(ExpectedDigestsError, match=r"alpha-0\.2\.0\.crate"):
        publish.run(digest_rig.root, config.LadingConfig(), initial, options=options)

    assert not digest_rig.build_directory.exists(), (
        "the changed plan must not be staged"
    )
    assert not digest_rig.cargo.calls, "nothing may be packaged or published"


@pytest.mark.parametrize("phase", ["package", "publish"])
def test_each_phase_requires_a_new_archive(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    """A command that reports success must produce the archive it is checking."""
    if phase == "package":
        existing = digest_rig.root / "target" / "package" / "alpha-0.1.0.crate"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(PLAIN_ARCHIVE)
        del digest_rig.cargo.packaged["alpha"]
    else:
        digest_rig.cargo.uploaded["alpha"] = None

    with pytest.raises(ArchiveUnavailableError, match=r"existing archive.*unchanged"):
        digest_rig.run(monkeypatch, expect_digests=digest_rig.digests_file())

    expected_publish = [] if phase == "package" else ["alpha"]
    assert digest_rig.cargo.crates_run("publish") == expected_publish, (
        "the pipeline must stop at the unchecked archive"
    )


@pytest.mark.parametrize("use_scratch", [True, False], ids=["current", "historical"])
def test_publish_reads_the_archive_in_the_expected_cargo_layout(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch, *, use_scratch: bool
) -> None:
    """Review both observed Cargo layouts independently of the package copy."""
    digest_rig.cargo.build_name = "compile-output"
    digest_rig.cargo.publish_in_scratch = use_scratch

    result = digest_rig.run(
        monkeypatch, expect_digests=digest_rig.digests_file(), cleanup=False
    )

    assert "alpha 0.1.0: verified (dry-run publish archive matches)" in result, (
        "the dry-run must check the bytes in the private output directory"
    )


def test_plan_from_uses_the_supplied_graph_without_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Derive a plan without calling workspace discovery or its runner."""
    graph = make_workspace(tmp_path)

    def unexpected_discovery(*_args: object, **_kwargs: object) -> typ.Never:
        """Fail if the planning query enters the discovery path."""
        message = "Planning from a supplied graph must not run Cargo"
        raise AssertionError(message)

    monkeypatch.setattr(workspace, "load_workspace", unexpected_discovery)
    planning = PublicationPlanning(
        config.LadingConfig(), tmp_path, locked=True, runner=unexpected_discovery
    )

    assert planning.plan_from(graph).publishable == graph.crates, (
        "the plan must use the supplied graph"
    )


def test_discover_workspace_requests_fresh_locked_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Explicit discovery requests the configured lock and redactor every time."""
    graph = make_workspace(tmp_path)
    calls: list[Path] = []
    redact_details = str.upper

    def discover(
        root: Path, *, locked: bool, redact: cabc.Callable[[str], str]
    ) -> workspace.WorkspaceGraph:
        """Return the graph while recording the discovery boundary."""
        calls.append(root)
        assert locked, "checked discovery must use the lockfile"
        assert redact("secret") == "SECRET", "discovery must use the supplied redactor"
        return graph

    monkeypatch.setattr(workspace, "load_workspace", discover)
    planning = PublicationPlanning(
        config.LadingConfig(), tmp_path, locked=True, redact=redact_details
    )

    assert planning.discover_workspace() is graph, "return the discovered graph"
    assert planning.discover_workspace() is graph, "discovery stays explicit on retry"
    assert calls == [tmp_path, tmp_path], "each explicit call requests a fresh graph"
