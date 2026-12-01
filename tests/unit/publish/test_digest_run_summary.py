"""Unit tests for rendering archive outcomes in the publish summary."""

import typing as typ

from lading.commands.publish_archive_check import ArchiveVerifier
from lading.commands.publish_archive_outcomes import ArchiveRecorder, LoggingObserver
from lading.commands.publish_digest_files import sha256_file
from lading.commands.publish_digest_report import archive_summary
from lading.commands.publish_digests import ExpectedDigests
from lading.commands.publish_target_dir import CargoOutputDirectories, archive_stamp

from .conftest import make_crate

if typ.TYPE_CHECKING:
    from pathlib import Path


def test_summary_names_the_digest_source_then_each_outcome(tmp_path: Path) -> None:
    """Presentation lives in the summary code, not in the verifier."""
    verifier = ArchiveVerifier(
        ExpectedDigests("digests.txt", {}),
        lambda root: CargoOutputDirectories(root, root),
        lambda name, version: None,
        ArchiveRecorder(LoggingObserver()),
        sha256_file,
        archive_stamp,
    )
    crate = make_crate(tmp_path, "alpha")
    verifier.mark_unverified(crate, "no archive")

    lines = archive_summary(verifier)

    assert lines == (
        "Archive checks against digests.txt:",
        "- alpha 0.1.0: unverified (no archive)",
    ), "the header names the file and each crate gets one line"
