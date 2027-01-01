"""Pipeline tests for ``lading publish --record-digests``."""

import re
import tempfile
import typing as typ
from pathlib import Path

import msgspec
import pytest
from hypothesis import given
from hypothesis import strategies as st

from lading.commands import (
    publish_cargo_config_files,
    publish_cargo_phase,
    publish_digest_files,
    publish_digest_record,
    publish_digests,
    publish_options,
)
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    ExpectedDigestsError,
    PublishPreflightError,
)
from lading.commands.publish_plan import plan_publication
from tests.helpers.publish_digests import CRATE_NAMES, PLAIN_ARCHIVE, digest

from .conftest import make_config

if typ.TYPE_CHECKING:
    from tests.helpers.publish_digests import PublishRig


_RECORDED = Path("recorded.txt")


def _record(rig: PublishRig, monkeypatch: pytest.MonkeyPatch) -> str:
    """Record the rig's digests to ``recorded.txt`` in the workspace."""
    return rig.run(monkeypatch, record_digests=_RECORDED)


def test_recording_packages_every_crate_once_and_publishes_nothing(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One locked ``cargo package`` covers the plan and no publish runs."""
    summary = _record(digest_rig, monkeypatch)

    (command,) = digest_rig.cargo.subcommands("package")
    assert "--locked" in command, command
    assert command[command.index("--registry") + 1] == "crates-io", command
    assert "--target-dir" in command, "archives must come from a private directory"
    named = [command[at + 1] for at, arg in enumerate(command) if arg == "-p"]
    assert named == list(CRATE_NAMES), command
    assert not digest_rig.cargo.subcommands("publish"), "nothing may be published"
    assert not digest_rig.registry.requests, "recording must not query crates.io"
    recorded = (digest_rig.root / "recorded.txt").read_text(encoding="utf-8")
    assert recorded == "".join(
        f"{digest(PLAIN_ARCHIVE)}  {name}-0.1.0.crate\n" for name in CRATE_NAMES
    ), recorded
    assert "Archive digests recorded to" in summary, summary


def test_recorded_file_satisfies_a_checked_publish(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The file written is the file ``--expect-digests`` accepts."""
    _record(digest_rig, monkeypatch)

    summary = digest_rig.run(
        monkeypatch, live=True, expect_digests=Path("recorded.txt")
    )

    assert digest_rig.cargo.crates_run("publish") == list(CRATE_NAMES), summary


@pytest.mark.parametrize(
    ("overrides", "conflict"),
    [
        ({"live": True}, "--live"),
        ({"expect_digests": Path("digests.txt")}, "--expect-digests"),
    ],
    ids=["live", "expect_digests"],
)
def test_recording_refuses_conflicting_options(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, typ.Any],
    conflict: str,
) -> None:
    """Recording never publishes or checks in the same run."""
    with pytest.raises(ExpectedDigestsError, match=f"combined with {conflict}"):
        digest_rig.run(monkeypatch, record_digests=_RECORDED, **overrides)

    assert not digest_rig.cargo.calls, "refused before anything runs"


def test_recording_needs_a_resolved_cargo_environment(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without it an alternate default registry could be missed."""
    with pytest.raises(ExpectedDigestsError, match="--record-digests needs"):
        digest_rig.run(monkeypatch, record_digests=_RECORDED, cargo_environment=None)


def test_recording_refuses_an_alternate_default_registry(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checked publish would refuse it, so recording does too."""
    environment = CargoEnvironment("internal", None)

    with pytest.raises(ExpectedDigestsError, match="--record-digests supports"):
        digest_rig.run(monkeypatch, record_digests=_RECORDED, environment=environment)

    assert not digest_rig.cargo.calls, "refused before anything is packaged"


@pytest.mark.parametrize("name", ["config", "config.toml"])
def test_recording_refuses_member_cargo_configuration(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Packaging from the root would silently ignore it."""
    config = digest_rig.root / CRATE_NAMES[-1] / ".cargo" / name
    config.parent.mkdir(parents=True)
    config.write_text('[env]\nFLAG = "1"\n', encoding="utf-8")

    with pytest.raises(ExpectedDigestsError, match=f"ignore .*/.cargo/{name}"):
        _record(digest_rig, monkeypatch)

    assert not digest_rig.cargo.calls, "refused before anything is packaged"


def test_empty_plan_packages_nothing_and_writes_an_empty_file(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no ``-p`` Cargo would package unpublishable crates too."""
    workspace = digest_rig.workspace()
    unpublishable = msgspec.structs.replace(
        workspace,
        crates=tuple(
            msgspec.structs.replace(crate, publish=False) for crate in workspace.crates
        ),
    )
    monkeypatch.setattr(type(digest_rig), "workspace", lambda _rig: unpublishable)

    summary = _record(digest_rig, monkeypatch)

    assert not digest_rig.cargo.subcommands("package"), "nothing may be packaged"
    recorded = (digest_rig.root / "recorded.txt").read_text(encoding="utf-8")
    assert not recorded, recorded
    assert "Archive digests recorded to" in summary, summary


def test_recording_without_a_private_output_is_refused(
    digest_rig: PublishRig, tmp_path: Path
) -> None:
    """Archives from a shared directory cannot be trusted."""
    request = publish_options._DispatchRequest(
        typ.cast("typ.Any", None),
        typ.cast("typ.Any", None),
        publish_options.PublishExecutionOptions(
            live=False, allow_dirty=False, record_digests=tmp_path / "recorded.txt"
        ),
        digest_rig.cargo,
    )

    with pytest.raises(ArchiveUnavailableError, match="a private Cargo output"):
        publish_digest_record.package_and_record(request)

    assert not digest_rig.cargo.calls, "nothing may be packaged"
    assert not (tmp_path / "recorded.txt").exists(), "nothing may be written"


def test_failed_packaging_keeps_the_previous_file(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed run must not damage what an earlier one recorded."""
    previous = digest_rig.root / "recorded.txt"
    previous.write_text("previous\n", encoding="utf-8")
    digest_rig.cargo.failing["package", "workspace"] = (101, "error: boom")

    with pytest.raises(PublishPreflightError, match="boom"):
        _record(digest_rig, monkeypatch)

    assert previous.read_text(encoding="utf-8") == "previous\n", "file changed"


def test_failed_replacement_keeps_the_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The new text goes to another file, which then replaces the old one."""
    target = tmp_path / "digests.txt"
    target.write_text("previous\n", encoding="utf-8")

    def refuse(*_args: object) -> typ.NoReturn:
        """Fail as a full disk or a permission error would."""
        message = "replacement refused"
        raise OSError(message)

    monkeypatch.setattr(Path, "replace", refuse)

    with pytest.raises(ExpectedDigestsError, match="replacement refused"):
        publish_digest_files.write_digests(target, {"a-0.1.0.crate": "0" * 64})

    assert target.read_text(encoding="utf-8") == "previous\n", "file changed"


def _limit_beta(
    rig: PublishRig, monkeypatch: pytest.MonkeyPatch, registries: tuple[str, ...]
) -> None:
    """Give ``beta`` the ``publish`` list ``registries``."""
    workspace = rig.workspace()
    limited = msgspec.structs.replace(
        workspace,
        crates=tuple(
            msgspec.structs.replace(crate, publish_registries=registries)
            if crate.name == "beta"
            else crate
            for crate in workspace.crates
        ),
    )
    monkeypatch.setattr(type(rig), "workspace", lambda _rig: limited)


def test_recording_refuses_a_crate_limited_to_another_registry(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its digest could never be checked against crates.io."""
    _limit_beta(digest_rig, monkeypatch, ("internal",))

    with pytest.raises(ExpectedDigestsError, match="--record-digests supports"):
        _record(digest_rig, monkeypatch)

    assert not digest_rig.cargo.calls, "refused before Cargo runs"
    assert not (digest_rig.root / "recorded.txt").exists(), "nothing may be written"


def test_recording_accepts_a_crate_that_also_allows_crates_io(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Allowing a second registry does not rule crates.io out."""
    _limit_beta(digest_rig, monkeypatch, ("crates-io", "internal"))

    _record(digest_rig, monkeypatch)

    recorded = (digest_rig.root / "recorded.txt").read_text(encoding="utf-8")
    assert "beta-0.1.0.crate" in recorded, recorded


@pytest.mark.parametrize(
    ("registries", "expected"),
    [
        (("internal",), (("beta", ("internal",)),)),
        (("crates-io", "internal"), ()),
        (("crates-io",), ()),
    ],
    ids=["other_only", "both", "crates_io_only"],
)
def test_crates_limited_elsewhere_names_only_those_ruling_crates_io_out(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    registries: tuple[str, ...],
    expected: tuple[tuple[str, tuple[str, ...]], ...],
) -> None:
    """The registry refusal of both digest modes rests on this query."""
    _limit_beta(digest_rig, monkeypatch, registries)
    plan = plan_publication(digest_rig.workspace(), make_config())

    assert publish_digests.crates_limited_elsewhere(plan) == expected, registries


def test_digest_run_cargo_flags_fix_lockfile_registry_and_output(
    tmp_path: Path,
) -> None:
    """A flag lost here would record a different archive from the upload."""
    options = publish_options.PublishExecutionOptions(
        live=False,
        allow_dirty=False,
        locked=True,
        archive_output=tmp_path / "output",
    )

    flags = publish_cargo_phase.cargo_flags(options, tmp_path / "crate")

    assert "--locked" in flags, flags
    assert flags[flags.index("--registry") + 1] == "crates-io", flags
    assert flags[flags.index("--target-dir") + 1] == str(tmp_path / "output"), flags
    assert "--allow-dirty" not in flags, flags


def test_member_config_files_stop_below_the_workspace_root(tmp_path: Path) -> None:
    """Root configuration applies to recording; only what is below does not."""
    crate_root = tmp_path / "crates" / "alpha"
    for directory, name in (
        (tmp_path, "config.toml"),
        (tmp_path / "crates", "config"),
        (crate_root, "config.toml"),
    ):
        (directory / ".cargo").mkdir(parents=True)
        (directory / ".cargo" / name).write_text("", encoding="utf-8")

    found = publish_cargo_config_files.member_config_files(tmp_path, crate_root)

    assert list(found) == [
        crate_root / ".cargo" / "config.toml",
        tmp_path / "crates" / ".cargo" / "config",
    ], "the workspace root's own file must not be listed"


def test_failed_packaging_writes_no_file(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partial record would look like a complete one."""
    digest_rig.cargo.failing["package", "workspace"] = (101, "error: boom")

    with pytest.raises(PublishPreflightError, match="boom"):
        _record(digest_rig, monkeypatch)

    assert not (digest_rig.root / "recorded.txt").exists(), "nothing may be written"


def test_missing_archive_writes_no_file(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every planned crate must have produced an archive."""
    del digest_rig.cargo.packaged["beta"]

    with pytest.raises(ArchiveUnavailableError, match=re.escape("beta-0.1.0.crate")):
        _record(digest_rig, monkeypatch)

    assert not (digest_rig.root / "recorded.txt").exists(), "nothing may be written"


def test_unwritable_digest_file_is_reported(tmp_path: Path) -> None:
    """A path that cannot be replaced raises the digest error, naming it."""
    target = tmp_path / "taken"
    target.mkdir()

    with pytest.raises(ExpectedDigestsError, match="Cannot write recorded digests"):
        publish_digest_files.write_digests(target, {})


@given(
    st.dictionaries(
        st.from_regex(
            r"[a-z][a-z0-9_-]{0,20}-[0-9]\.[0-9]\.[0-9]\.crate", fullmatch=True
        ),
        st.from_regex(r"[0-9a-f]{64}", fullmatch=True),
        max_size=5,
    )
)
def test_written_digests_read_back_unchanged(digests: dict[str, str]) -> None:
    """Whatever is recorded, ``--expect-digests`` reads exactly that."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "nested" / "digests.txt"
        publish_digest_files.write_digests(path, digests)

        loaded = publish_digest_files.load_expected_digests(path)

    assert loaded.digests == digests, publish_digests.format_digest_text(digests)
