"""Test archive decisions without a runner, network, ledger or observer."""

from pathlib import Path

import pytest

from lading.commands.publish_archive_outcomes import ArchiveOutcome
from lading.commands.publish_archive_policy import (
    UPLOADED,
    ArchiveComparison,
    PublishedDecision,
    decide_local_archive,
    decide_published_archive,
)
from lading.commands.publish_digests import ExpectedDigests
from lading.commands.publish_errors import (
    PublishedArchiveConflictError,
    UploadedArchiveMismatchError,
)

from lading.workspace import WorkspaceCrate

_EXPECTED = "1" * 64
_DIFFERENT = "2" * 64


@pytest.mark.parametrize(
    ("actual", "prior", "outcome", "error"),
    [
        pytest.param(_EXPECTED, None, ArchiveOutcome.VERIFIED, None, id="matches"),
        pytest.param(
            _EXPECTED, ArchiveOutcome.UNVERIFIED, None, None, id="keep-warning"
        ),
        pytest.param(
            _DIFFERENT,
            ArchiveOutcome.UNVERIFIED,
            ArchiveOutcome.MISMATCH,
            UploadedArchiveMismatchError,
            id="mismatch-overrides-warning",
        ),
    ],
)
def test_local_archive_decision(
    actual: str,
    prior: ArchiveOutcome | None,
    outcome: ArchiveOutcome | None,
    error: type[Exception] | None,
) -> None:
    """Decide verification or failure before the caller records anything."""
    comparison = ArchiveComparison(_EXPECTED, actual, "alpha 0.1.0", "digests.txt")
    decision = decide_local_archive(comparison, UPLOADED, prior)

    assert decision.outcome is outcome, "select the applicable archive outcome"
    if error is None:
        assert decision.error is None, "matches require no exception"
    else:
        assert isinstance(decision.error, error), "use the phase's error class"
        assert _EXPECTED in str(decision.error), "include the expected digest"
        assert actual in str(decision.error), "include the observed digest"


@pytest.mark.parametrize(
    ("published", "prior", "outcome", "publication"),
    [
        pytest.param(None, None, None, PublishedDecision.PROCEED, id="absent"),
        pytest.param(
            _EXPECTED,
            None,
            ArchiveOutcome.ALREADY_PUBLISHED,
            PublishedDecision.SKIP,
            id="identical",
        ),
        pytest.param(
            _EXPECTED,
            ArchiveOutcome.UNVERIFIED,
            None,
            PublishedDecision.SKIP,
            id="identical-keeps-warning",
        ),
        pytest.param(
            _DIFFERENT,
            None,
            ArchiveOutcome.CONFLICT,
            PublishedDecision.REFUSE,
            id="conflict",
        ),
    ],
)
def test_published_archive_decision(
    published: str | None,
    prior: ArchiveOutcome | None,
    outcome: ArchiveOutcome | None,
    publication: PublishedDecision,
) -> None:
    """Use the supplied lookup result to choose the next publication step."""
    crate = WorkspaceCrate(
        name="alpha",
        version="0.1.0",
        manifest_path=Path("/workspace/alpha/Cargo.toml"),
        root_path=Path("/workspace/alpha"),
        publish=True,
        readme_is_workspace=False,
        dependencies=(),
    )
    expected = ExpectedDigests("digests.txt", {"alpha-0.1.0.crate": _EXPECTED})
    decision = decide_published_archive(expected, crate, published, prior)

    assert decision.outcome is outcome, "select the registry outcome"
    assert decision.publication is publication, "return the explicit publish decision"
    if outcome is ArchiveOutcome.CONFLICT:
        assert isinstance(decision.error, PublishedArchiveConflictError), (
            "an immutable published version cannot be overwritten"
        )
    else:
        assert decision.error is None, "absence or an identical match is allowed"
