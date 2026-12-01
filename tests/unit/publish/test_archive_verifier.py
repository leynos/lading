"""Unit tests for :class:`~lading.commands.publish_archive_check.ArchiveVerifier`."""

import typing as typ
from unittest import mock

import pytest

from lading.commands.publish_archive_check import (
    PACKAGED,
    ArchiveVerifier,
    PublishedDecision,
    create_verifier,
)
from lading.commands.publish_archive_outcomes import (
    ArchiveOutcome,
    ArchiveRecorder,
    CrateOutcome,
)
from lading.commands.publish_digest_files import sha256_file
from lading.commands.publish_digest_report import archive_summary
from lading.commands.publish_digests import ExpectedDigests
from lading.commands.publish_errors import (
    ArchiveMismatchError,
    ArchiveUnavailableError,
)
from lading.commands.publish_registry import PublishedArchiveUnavailableError
from lading.commands.publish_target_dir import CargoOutputDirectories, archive_stamp
from lading.utils import metrics
from tests.helpers.publish_digests import (
    PLAIN_ARCHIVE,
    FakeCargo,
    digest,
)

from .conftest import make_crate

if typ.TYPE_CHECKING:
    import collections.abc as cabc
    from pathlib import Path

    from lading.runtime import CommandRunner


def _verifier(runner: CommandRunner) -> ArchiveVerifier:
    """Return a verifier expecting ``PLAIN_ARCHIVE`` for crate ``alpha``."""
    expected = ExpectedDigests("d", {"alpha-0.1.0.crate": digest(PLAIN_ARCHIVE)})
    return create_verifier(expected, runner, _not_published)


def test_missing_archive_is_reported_with_its_path(tmp_path: Path) -> None:
    """``cargo package`` that wrote nothing cannot be treated as a match."""
    crate = make_crate(tmp_path, "alpha")
    verifier = _verifier(FakeCargo())
    previous = verifier.snapshot_archive(crate, crate.root_path, PACKAGED)

    with pytest.raises(ArchiveUnavailableError) as excinfo:
        verifier.check_archive(crate, PACKAGED, previous=previous)

    assert "alpha-0.1.0.crate" in str(excinfo.value), "the path must be named"
    assert [decided.outcome for decided in verifier.recorder.outcomes] == [
        ArchiveOutcome.UNAVAILABLE
    ], "the crate is recorded as unavailable, never as verified"


def test_failed_snapshot_does_not_record_an_outcome(tmp_path: Path) -> None:
    """Inspecting candidate paths leaves the command's outcome ledger alone."""
    crate = make_crate(tmp_path, "alpha")
    verifier = _verifier(FakeCargo())
    verifier.locate_target = mock.Mock(
        side_effect=ArchiveUnavailableError("cannot locate Cargo output")
    )

    with pytest.raises(ArchiveUnavailableError, match="cannot locate Cargo output"):
        verifier.snapshot_archive(crate, crate.root_path, PACKAGED)

    assert not verifier.recorder.outcomes, "the caller owns outcome recording"


def test_outcomes_are_kept_in_decision_order(tmp_path: Path) -> None:
    """The summary lists crates in the order their outcomes were decided."""
    first = make_crate(tmp_path, "alpha")
    cargo = FakeCargo(packaged={"alpha": PLAIN_ARCHIVE})
    verifier = _verifier(cargo)
    previous = verifier.snapshot_archive(first, first.root_path, PACKAGED)
    cargo(("cargo", "package"), cwd=first.root_path)
    second = make_crate(tmp_path, "beta")

    verifier.mark_unverified(second, "no archive")
    verifier.check_archive(first, PACKAGED, previous=previous)

    assert [outcome.crate for outcome in verifier.recorder.outcomes] == [
        "beta",
        "alpha",
    ], "outcomes must keep the order they were decided in"
    assert verifier.recorder.outcomes[0].outcome is ArchiveOutcome.UNVERIFIED, (
        "the unmatched crate must be recorded as unverified"
    )


def test_mismatch_leaves_a_mismatch_outcome(tmp_path: Path) -> None:
    """A refused archive is recorded as a mismatch before the error escapes."""
    crate = make_crate(tmp_path, "alpha")
    cargo = FakeCargo(packaged={"alpha": b"different"})
    verifier = _verifier(cargo)
    previous = verifier.snapshot_archive(crate, crate.root_path, PACKAGED)
    cargo(("cargo", "package"), cwd=crate.root_path)

    with pytest.raises(ArchiveMismatchError):
        verifier.check_archive(crate, PACKAGED, previous=previous)

    assert verifier.recorder.outcomes[0].outcome is ArchiveOutcome.MISMATCH, (
        "a refused archive must be recorded as a mismatch"
    )


def test_target_lookup_reads_cargo_metadata_without_echoing_it(
    tmp_path: Path,
) -> None:
    """The metadata JSON is captured for the target directory, never relayed."""
    crate = make_crate(tmp_path, "alpha")
    cargo = FakeCargo(packaged={"alpha": PLAIN_ARCHIVE})
    echoes: list[tuple[tuple[str, ...], bool]] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        echo_stdout: bool = True,
    ) -> tuple[int, str, str]:
        """Record whether each command would be echoed, then run the fake."""
        echoes.append((tuple(command), echo_stdout))
        return cargo(command, cwd=cwd, env=env, echo_stdout=echo_stdout)

    verifier = _verifier(runner)
    previous = verifier.snapshot_archive(crate, crate.root_path, PACKAGED)
    cargo(("cargo", "package"), cwd=crate.root_path)
    verifier.check_archive(crate, PACKAGED, previous=previous)

    metadata = [echo for command, echo in echoes if command[1] == "metadata"]
    assert metadata == [False], "cargo metadata output must not be echoed"


class _RecordingObserver:
    """An observer double that remembers what it was told."""

    def __init__(self) -> None:
        """Start with nothing observed."""
        self.seen: list[CrateOutcome] = []
        self.announcements = 0

    def outcome_decided(self, decided: CrateOutcome) -> None:
        """Remember ``decided`` and count the announcement."""
        self.announcements += 1
        self.seen.append(decided)


def _injected(
    tmp_path: Path, published: str | None
) -> tuple[ArchiveVerifier, _RecordingObserver]:
    """Build a verifier from injected parts only: no Cargo, no network, no logs."""
    observer = _RecordingObserver()
    expected = ExpectedDigests("d", {"alpha-0.1.0.crate": digest(PLAIN_ARCHIVE)})
    verifier = ArchiveVerifier(
        expected,
        lambda root: CargoOutputDirectories(root / "target", root / "target"),
        lambda name, version: published,
        ArchiveRecorder(observer),
        sha256_file,
        archive_stamp,
    )
    return verifier, observer


def test_outcome_query_does_not_fetch_or_notify(tmp_path: Path) -> None:
    """Reading an outcome does not trigger comparison or transport work."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, None)
    fetch = mock.Mock()
    verifier.fetch = fetch

    assert verifier.recorder.outcome_of(crate) is None, (
        "the crate has no recorded outcome"
    )
    fetch.assert_not_called()
    assert not observer.seen, "a query cannot notify the archive observer"


def test_settling_a_published_version_is_an_explicit_command(tmp_path: Path) -> None:
    """The command records the decision and tells the observer."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, digest(PLAIN_ARCHIVE))

    skipped = verifier.settle_published(crate)

    assert skipped is PublishedDecision.SKIP, (
        "an identical archive means the crate is skipped"
    )
    assert verifier.recorder.outcome_of(crate) is ArchiveOutcome.ALREADY_PUBLISHED, (
        "the outcome must be recorded"
    )
    assert [item.outcome for item in observer.seen] == [
        ArchiveOutcome.ALREADY_PUBLISHED
    ], "the observer must be told exactly once"


def test_settling_an_unpublished_version_decides_nothing(tmp_path: Path) -> None:
    """A version crates.io does not hold is neither recorded nor announced."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, None)

    assert verifier.settle_published(crate) is PublishedDecision.PROCEED, (
        "not published means proceed"
    )
    assert not verifier.recorder.outcomes, "nothing may be recorded"
    assert not observer.seen, "nothing may be announced"


def test_verifier_compares_archives_through_an_injected_locator(
    tmp_path: Path,
) -> None:
    """The outcome logic needs no Cargo: the locator is a plain function."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, None)
    package_dir = crate.root_path / "target" / "package"
    package_dir.mkdir(parents=True)
    previous = verifier.snapshot_archive(crate, crate.root_path, PACKAGED)
    (package_dir / "alpha-0.1.0.crate").write_bytes(PLAIN_ARCHIVE)

    verifier.check_archive(crate, PACKAGED, previous=previous)

    assert [item.outcome for item in observer.seen] == [ArchiveOutcome.VERIFIED], (
        "a matching archive found through the injected locator is verified"
    )


def _unavailable_fetch(name: str, version: str) -> str | None:
    """Fail the way the crates.io fetcher does when it gives up."""
    message = f"Could not fetch {name} {version}"
    raise PublishedArchiveUnavailableError(message)


def _not_published(name: str, version: str) -> str | None:
    """Report every version as absent from crates.io."""
    del name, version


def test_failed_lookup_is_recorded_and_counted_as_unavailable(tmp_path: Path) -> None:
    """The deciding command records, counts and reports a failed lookup."""
    metrics.reset()
    crate = make_crate(tmp_path, "alpha")
    expected = ExpectedDigests("d", {"alpha-0.1.0.crate": digest(PLAIN_ARCHIVE)})
    verifier = create_verifier(expected, FakeCargo(), _unavailable_fetch)

    with pytest.raises(PublishedArchiveUnavailableError):
        verifier.settle_published(crate)

    assert verifier.recorder.outcome_of(crate) is ArchiveOutcome.UNAVAILABLE, (
        "the failed lookup is recorded as unavailable"
    )
    assert metrics.counter_value("publish.archive_check", outcome="unavailable") == 1, (
        "and counted under the archive-check counter"
    )
    assert "alpha 0.1.0: unavailable" in "\n".join(archive_summary(verifier)), (
        "and listed in the publish summary"
    )


def test_cargo_reported_version_missing_from_crates_io_is_unavailable(
    tmp_path: Path,
) -> None:
    """A version Cargo says exists but crates.io does not serve is unavailable."""
    crate = make_crate(tmp_path, "alpha")
    expected = ExpectedDigests("d", {"alpha-0.1.0.crate": digest(PLAIN_ARCHIVE)})
    verifier = create_verifier(expected, FakeCargo(), _not_published)

    with pytest.raises(ArchiveUnavailableError):
        verifier.confirm_already_published(crate)

    assert verifier.recorder.outcome_of(crate) is ArchiveOutcome.UNAVAILABLE, (
        "the uncomparable version is recorded as unavailable"
    )


def test_archive_verifier_uses_injected_stamp_and_hash(tmp_path: Path) -> None:
    """Check a synthetic Cargo output without reading an archive file."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, None)
    archive = crate.root_path / "target" / "package" / "alpha-0.1.0.crate"
    reads: list[Path] = []

    def hash_archive(path: Path) -> str:
        """Record the chosen archive and return its synthetic digest."""
        reads.append(path)
        return digest(PLAIN_ARCHIVE)

    verifier.stamp_archive = lambda _path: (1, 2, 3, 4, 5)
    verifier.hash_archive = hash_archive
    verifier.check_archive(crate, PACKAGED, previous=((archive, None),))

    assert reads == [archive], "the verifier must hash through the supplied adapter"
    assert observer.seen[0].outcome is ArchiveOutcome.VERIFIED, (
        "report the verified result"
    )


def test_archive_stamp_must_stay_stable_while_hashing(tmp_path: Path) -> None:
    """A digest is unusable if the selected archive changes during the read."""
    crate = make_crate(tmp_path, "alpha")
    verifier, observer = _injected(tmp_path, None)
    archive = crate.root_path / "target" / "package" / "alpha-0.1.0.crate"
    verifier.stamp_archive = mock.Mock(side_effect=[(1, 2, 3, 4, 5), (1, 2, 3, 4, 6)])
    verifier.hash_archive = mock.Mock(return_value=digest(PLAIN_ARCHIVE))

    with pytest.raises(
        ArchiveUnavailableError, match="changed while it was being hashed"
    ):
        verifier.check_archive(crate, PACKAGED, previous=((archive, None),))

    assert observer.seen[0].outcome is ArchiveOutcome.UNAVAILABLE, (
        "a changed archive cannot be recorded as verified"
    )
