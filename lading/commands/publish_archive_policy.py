"""Decide the outcome of local and published archive comparisons.

The archive verifier supplies digests and the Cargo phase to these pure
decisions. Each decision carries an outcome and any failure to report.
The verifier owns hashing, registry calls and outcome recording.
"""

import dataclasses as dc
import enum
import typing as typ

from lading.commands.publish_archive_outcomes import ArchiveOutcome
from lading.commands.publish_errors import (
    ArchiveMismatchError,
    PublishedArchiveConflictError,
    PublishPreflightError,
    UploadedArchiveMismatchError,
)

if typ.TYPE_CHECKING:
    from lading.commands.publish_digests import ExpectedDigests
    from lading.workspace import WorkspaceCrate


class PublishedDecision(enum.Enum):
    """Whether publication still needs to run for a version."""

    PROCEED = enum.auto()
    SKIP = enum.auto()
    REFUSE = enum.auto()


@dc.dataclass(frozen=True, slots=True)
class ArchiveDecision:
    """A pure comparison result for the caller to record or raise."""

    outcome: ArchiveOutcome | None = None
    detail: str = ""
    error: PublishPreflightError | None = None
    publication: PublishedDecision = PublishedDecision.PROCEED


@dc.dataclass(frozen=True, slots=True)
class ArchiveComparison:
    """An expected digest set against the digest actually found."""

    expected: str
    actual: str
    crate_label: str
    source: str

    @property
    def is_match(self) -> bool:
        """Whether the two digests are the same."""
        return self.expected == self.actual

    def describe(self) -> str:
        """Render both digests the way every mismatch message presents them."""
        return f"expected sha256 {self.expected}, actual sha256 {self.actual}"


@dc.dataclass(frozen=True, slots=True)
class ArchivePhase:
    """How a check on a local archive words and classifies its failure.

    The packaged and uploaded checks differ only in this vocabulary and in the
    error class, so one method owns the comparison and each phase supplies it.
    """

    error_cls: type[PublishPreflightError]
    differs_message: str
    matches_detail: str
    differs_detail: str


PACKAGED = ArchivePhase(
    error_cls=ArchiveMismatchError,
    differs_message=(
        "The archive for crate {crate} differs from the digest expected in "
        "{source}; refusing to publish it"
    ),
    matches_detail="packaged archive matches",
    differs_detail="packaged archive differs",
)
DRY_RUN_PUBLISH = ArchivePhase(
    error_cls=ArchiveMismatchError,
    differs_message=(
        "The archive cargo publish --dry-run packaged for crate {crate} differs "
        "from the digest expected in {source}"
    ),
    matches_detail="dry-run publish archive matches",
    differs_detail="dry-run publish archive differs",
)
UPLOADED = ArchivePhase(
    error_cls=UploadedArchiveMismatchError,
    differs_message=(
        "The uploaded bytes for crate {crate} differ from the digest expected "
        "in {source}, and the upload cannot be undone"
    ),
    matches_detail="uploaded archive matches",
    differs_detail="uploaded archive differs",
)


def decide_local_archive(
    comparison: ArchiveComparison,
    phase: ArchivePhase,
    previous: ArchiveOutcome | None,
) -> ArchiveDecision:
    """Classify a local archive and preserve an earlier unverified result."""
    if not comparison.is_match:
        summary = phase.differs_message.format(
            crate=comparison.crate_label, source=comparison.source
        )
        return ArchiveDecision(
            ArchiveOutcome.MISMATCH,
            phase.differs_detail,
            phase.error_cls(f"{summary} ({comparison.describe()})"),
        )
    if previous is ArchiveOutcome.UNVERIFIED:
        return ArchiveDecision()
    return ArchiveDecision(ArchiveOutcome.VERIFIED, phase.matches_detail)


def decide_published_archive(
    expected: ExpectedDigests,
    crate: WorkspaceCrate,
    published: str | None,
    previous: ArchiveOutcome | None,
) -> ArchiveDecision:
    """Classify the registry's answer without fetching, recording or logging."""
    if published is None:
        return ArchiveDecision()
    comparison = ArchiveComparison(
        expected.digest_for(crate),
        published,
        f"{crate.name} {crate.version}",
        expected.source,
    )
    if not comparison.is_match:
        message = (
            f"Crate {comparison.crate_label} is already published with a "
            f"different archive ({comparison.describe()}). A "
            "published version cannot be replaced; release a new version"
        )
        return ArchiveDecision(
            ArchiveOutcome.CONFLICT,
            "published archive differs",
            PublishedArchiveConflictError(message),
            publication=PublishedDecision.REFUSE,
        )
    if previous is ArchiveOutcome.UNVERIFIED:
        return ArchiveDecision(publication=PublishedDecision.SKIP)
    return ArchiveDecision(
        ArchiveOutcome.ALREADY_PUBLISHED,
        "skipping cargo publish",
        publication=PublishedDecision.SKIP,
    )
