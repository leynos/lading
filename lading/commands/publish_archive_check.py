"""Compare crate archives with the digests ``--expect-digests`` recorded.

:class:`ArchiveVerifier` is the unit that computes and compares digests and
coordinates comparisons and publishes outcomes through its recorder. Its
ports supply where Cargo wrote an
archive (:mod:`lading.commands.publish_target_dir`), what crates.io holds
(:mod:`lading.commands.publish_registry`), and who is told of each decision
(:class:`~lading.commands.publish_archive_outcomes.ArchiveObserver`). Rendering
for the publish summary lives in :mod:`lading.commands.publish_digest_report`.

The pipeline records registry decisions before packaging, checks the archive
after packaging and publishing, and records unverified crates when dry runs
downgrade an applicable failure. A post-upload mismatch fails the run.

Examples
--------
>>> PACKAGED.matches_detail
'packaged archive matches'
"""

import collections.abc as cabc
import dataclasses as dc
import enum
import typing as typ
from pathlib import Path

from lading.commands.publish_archive_outcomes import (
    ArchiveOutcome,
    ArchiveRecorder,
    LoggingObserver,
)
from lading.commands.publish_archive_policy import (
    DRY_RUN_PUBLISH as DRY_RUN_PUBLISH,
)
from lading.commands.publish_archive_policy import (
    PACKAGED as PACKAGED,
)
from lading.commands.publish_archive_policy import (
    UPLOADED as UPLOADED,
)
from lading.commands.publish_archive_policy import (
    ArchiveComparison,
    ArchivePhase,
)
from lading.commands.publish_digest_files import sha256_file
from lading.commands.publish_digests import ExpectedDigests, crate_archive_filename
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    PublishedArchiveConflictError,
    PublishedArchiveUnavailableError,
)
from lading.commands.publish_target_dir import (
    CargoTargetLocator,
    archive_stamp,
    fresh_archive_path,
)

if typ.TYPE_CHECKING:
    from lading.commands.publish_registry import PublishedDigestFetcher
    from lading.commands.publish_target_dir import (
        ArchiveSnapshot,
        ArchiveStamp,
        CargoOutputDirectories,
    )
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceCrate


class PublishedDecision(enum.Enum):
    """Whether the pipeline still needs to package and publish a version."""

    PROCEED = enum.auto()
    SKIP = enum.auto()


@dc.dataclass(slots=True)
class ArchiveVerifier:
    """Compare crate archives with the caller's expected digests.

    One instance serves one publish run and remembers each crate's outcome.

    Parameters
    ----------
    expected : ExpectedDigests
        The validated digests, covering exactly the planned crates.
    locate_target : Callable[[Path], CargoOutputDirectories]
        Returns Cargo's target and build directories for a crate root.
    fetch : PublishedDigestFetcher
        Reports the digest of an already-published archive.
    recorder : ArchiveRecorder
        Stores and announces resolved archive outcomes.
    hash_archive : Callable[[Path], str]
        Read and hash the selected archive.
    stamp_archive : Callable[[Path], ArchiveStamp | None]
        Inspect a candidate file before and after Cargo runs.
    """

    expected: ExpectedDigests
    locate_target: cabc.Callable[[Path], CargoOutputDirectories]
    fetch: PublishedDigestFetcher
    recorder: ArchiveRecorder
    hash_archive: cabc.Callable[[Path], str]
    stamp_archive: cabc.Callable[[Path], ArchiveStamp | None]

    def _archive_paths(
        self, crate: WorkspaceCrate, crate_root: Path, phase: ArchivePhase
    ) -> tuple[Path, ...]:
        """Locate Cargo's candidate archive paths for the given subcommand."""
        directories = self.locate_target(crate_root)
        return directories.archive_paths(
            crate_archive_filename(crate), publishing=phase is not PACKAGED
        )

    def snapshot_archive(
        self, crate: WorkspaceCrate, crate_root: Path, phase: ArchivePhase
    ) -> ArchiveSnapshot:
        """Remember Cargo's possible output files before running the command.

        Returns
        -------
        ArchiveSnapshot
            Candidate paths and previous file identities and change times.

        Raises
        ------
        ArchiveUnavailableError
            If Cargo's output paths cannot be resolved or inspected.
        """
        try:
            return tuple(
                (path, self.stamp_archive(path))
                for path in self._archive_paths(crate, crate_root, phase)
            )
        except ArchiveUnavailableError:
            self.recorder.record(
                crate, ArchiveOutcome.UNAVAILABLE, "archive path could not be inspected"
            )
            raise

    def _digest_archive(self, previous: ArchiveSnapshot) -> str:
        """Hash the archive the preceding command produced."""
        path = fresh_archive_path(previous, stamp=self.stamp_archive)
        try:
            return self.hash_archive(path)
        except OSError as exc:
            message = f"Cannot read the archive at {path}: {exc}"
            raise ArchiveUnavailableError(message) from exc

    def check_archive(
        self,
        crate: WorkspaceCrate,
        crate_root: Path,
        phase: ArchivePhase,
        *,
        previous: ArchiveSnapshot | None = None,
    ) -> None:
        """Require the archive Cargo wrote for ``crate`` to match its digest.

        ``phase`` says whether it is the archive ``cargo package`` just wrote
        (:data:`PACKAGED`, checked before this crate is uploaded), the one
        ``cargo publish --dry-run`` packaged again (:data:`DRY_RUN_PUBLISH`),
        or the one ``cargo publish`` uploaded (:data:`UPLOADED`, which cannot
        be undone so the run fails loudly).

        Raises
        ------
        ArchiveMismatchError
            For :data:`PACKAGED` or :data:`DRY_RUN_PUBLISH` when the digest
            differs.
        UploadedArchiveMismatchError
            For :data:`UPLOADED` when the digest differs.
        ArchiveUnavailableError
            If the archive cannot be located or read, or was left unchanged.
            The crate is recorded as unavailable before the error propagates.
        """  # ruff: ignore[docstring-extraneous-exception]  # raised through phase.error_cls and _digest_archive
        try:
            candidates = (
                previous
                if previous is not None
                else tuple(
                    (path, None)
                    for path in self._archive_paths(crate, crate_root, phase)
                )
            )
            actual = self._digest_archive(candidates)
        except ArchiveUnavailableError:
            self.recorder.record(
                crate, ArchiveOutcome.UNAVAILABLE, "archive could not be read"
            )
            raise
        comparison = ArchiveComparison(self.expected.digest_for(crate), actual)
        if not comparison.is_match:
            self.recorder.record(crate, ArchiveOutcome.MISMATCH, phase.differs_detail)
            summary = phase.differs_message.format(
                crate=f"{crate.name} {crate.version}", source=self.expected.source
            )
            message = f"{summary} ({comparison.describe()})"
            raise phase.error_cls(message)
        if self.recorder.outcome_of(crate) is ArchiveOutcome.UNVERIFIED:
            # A dry run that could not package the crate keeps saying so: a
            # later archive matching does not undo that it went unchecked
            # where the failure was downgraded.
            return
        self.recorder.record(crate, ArchiveOutcome.VERIFIED, phase.matches_detail)

    def mark_unverified(self, crate: WorkspaceCrate, reason: str) -> None:
        """Record that no archive for ``crate`` could be compared."""
        self.recorder.record(crate, ArchiveOutcome.UNVERIFIED, reason)

    def fetch_published_digest(self, crate: WorkspaceCrate) -> str | None:
        """Fetch the digest crates.io holds for ``crate``'s version.

        The injected fetcher may contact crates.io and report transport
        telemetry. This method leaves the verifier's comparison outcomes alone.
        A failed lookup propagates as an error.

        Returns
        -------
        str | None
            The published archive's digest, or ``None`` when not yet published.

        Raises
        ------
        PublishedArchiveUnavailableError
            If the published archive cannot be fetched or hashed, so whether
            the version is published is unknown.
        """  # ruff: ignore[docstring-extraneous-exception]  # raised by the injected fetcher
        return self.fetch(crate.name, crate.version)

    def decide_published(self, crate: WorkspaceCrate) -> PublishedDecision:
        """Decide, record and report an already-published version (a command).

        Fetches the published digest, compares it with the expectation, records
        the outcome and tells the observer.

        Returns
        -------
        PublishedDecision
            Skip an identical published version or proceed with publication.

        Raises
        ------
        PublishedArchiveConflictError
            If the published archive differs from the expectation.
        PublishedArchiveUnavailableError
            If the published archive cannot be fetched or hashed; the crate is
            recorded as unavailable first.
        """
        try:
            published = self.fetch_published_digest(crate)
        except PublishedArchiveUnavailableError:
            detail = "published archive lookup failed"
            self.recorder.record(crate, ArchiveOutcome.UNAVAILABLE, detail)
            raise
        if published is None:
            return PublishedDecision.PROCEED
        comparison = ArchiveComparison(self.expected.digest_for(crate), published)
        if not comparison.is_match:
            self.recorder.record(
                crate, ArchiveOutcome.CONFLICT, "published archive differs"
            )
            message = (
                f"Crate {crate.name} {crate.version} is already published with a "
                f"different archive ({comparison.describe()}). A "
                "published version cannot be replaced; release a new version"
            )
            raise PublishedArchiveConflictError(message)
        if self.recorder.outcome_of(crate) is not ArchiveOutcome.UNVERIFIED:
            # An unverified crate keeps saying so: nothing was compared locally,
            # and the published bytes are not the archive this run packaged.
            self.recorder.record(
                crate, ArchiveOutcome.ALREADY_PUBLISHED, "skipping cargo publish"
            )
        return PublishedDecision.SKIP

    def confirm_already_published(self, crate: WorkspaceCrate) -> None:
        """Compare a version Cargo says exists, when the pre-publish check missed it.

        Raises
        ------
        ArchiveUnavailableError
            If crates.io does not serve the archive Cargo says exists, so it
            cannot be compared.
        PublishedArchiveConflictError
            If the published archive differs from the expectation.
        PublishedArchiveUnavailableError
            If the published archive cannot be fetched or hashed.
        """  # ruff: ignore[docstring-extraneous-exception]  # raised by decide_published
        if self.decide_published(crate) is PublishedDecision.PROCEED:
            self.recorder.record(
                crate, ArchiveOutcome.UNAVAILABLE, "crates.io does not serve it"
            )
            message = (
                f"cargo reports that crate {crate.name} {crate.version} is "
                "already published, but crates.io does not serve its archive, so "
                "it cannot be compared with the expected digest"
            )
            raise ArchiveUnavailableError(message)


def create_verifier(
    expected: ExpectedDigests,
    runner: CommandRunner,
    fetch: PublishedDigestFetcher,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> ArchiveVerifier:
    """Build the production verifier: Cargo-located archives, logged outcomes.

    Parameters
    ----------
    expected : ExpectedDigests
        The validated digests.
    runner : CommandRunner
        Runs ``cargo metadata`` to locate archives.
    fetch : PublishedDigestFetcher
        The caller-selected adapter for looking up published archives.
    redact : Callable[[str], str]
        Redact cargo metadata diagnostics before rendering.

    Returns
    -------
    ArchiveVerifier
        A verifier wired to a :class:`CargoTargetLocator` and a
        :class:`LoggingObserver`.
    """
    return ArchiveVerifier(
        expected,
        CargoTargetLocator(runner, redact).resolve,
        fetch,
        ArchiveRecorder(LoggingObserver()),
        sha256_file,
        archive_stamp,
    )
