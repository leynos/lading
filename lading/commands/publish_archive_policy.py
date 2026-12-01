"""Pure digest comparisons and the failure policy for each Cargo phase."""

import dataclasses as dc

from lading.commands.publish_errors import (
    ArchiveMismatchError,
    PublishPreflightError,
    UploadedArchiveMismatchError,
)


@dc.dataclass(frozen=True, slots=True)
class ArchiveComparison:
    """An expected digest set against the digest actually found."""

    expected: str
    actual: str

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
