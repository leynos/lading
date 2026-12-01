"""The live pipeline's failure boundary covers every archive-check failure.

``PublishError`` subclasses raised by the archive checks must reach the same
boundary as any other publish failure: the live pipeline logs which crate it
aborted on and how many were completed, and the publish command logs the
archive outcomes decided so far.
"""

import collections.abc as cabc
import dataclasses as dc
import json
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish_archive_check
from lading.commands.publish_errors import (
    ArchiveUnavailableError,
    PublishedArchiveConflictError,
    PublishError,
    UploadedArchiveMismatchError,
)
from lading.commands.publish_registry import (
    PublishedArchiveUnavailableError,
    PublishedDigestFetcher,
)
from tests.helpers.publish_digests import OTHER_ARCHIVE, PublishRig


def _lookup_fails_for_beta(rig: PublishRig) -> PublishedDigestFetcher:
    """Return a crates.io lookup that gives up for beta."""
    registry = rig.registry

    def fetch(name: str, version: str) -> str | None:
        """Fail beta's lookup and answer the rest from the fake registry."""
        if name == "beta":
            message = "Could not fetch the published archive for beta"
            raise PublishedArchiveUnavailableError(message)
        return registry(name, version)

    return fetch


def _beta_published_differently(rig: PublishRig) -> PublishedDigestFetcher:
    """Put a different archive for beta on the fake crates.io."""
    rig.registry.published["beta"] = OTHER_ARCHIVE
    return rig.registry


def _beta_uploaded_differently(rig: PublishRig) -> PublishedDigestFetcher:
    """Make the live ``cargo publish`` of beta upload other bytes."""
    rig.cargo.uploaded["beta"] = OTHER_ARCHIVE
    return rig.registry


@dc.dataclass(frozen=True, slots=True)
class _Failure:
    """How to provoke one archive-check failure, and what it records."""

    arrange: cabc.Callable[[PublishRig], PublishedDigestFetcher]
    error: type[PublishError]
    outcome: str


@pytest.mark.parametrize(
    "failure",
    [
        _Failure(
            _lookup_fails_for_beta, PublishedArchiveUnavailableError, "unavailable"
        ),
        _Failure(
            _beta_published_differently, PublishedArchiveConflictError, "conflict"
        ),
        _Failure(_beta_uploaded_differently, UploadedArchiveMismatchError, "mismatch"),
    ],
    ids=["lookup_unavailable", "published_conflict", "uploaded_mismatch"],
)
def test_archive_publish_errors_log_the_abort_and_the_outcomes(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: _Failure,
) -> None:
    """The abort context and the archive summary are logged for each failure."""
    caplog.set_level(logging.ERROR)
    fetcher = failure.arrange(digest_rig)

    with pytest.raises(failure.error):
        digest_rig.run(
            monkeypatch,
            live=True,
            expect_digests=digest_rig.digests_file(),
            published_digest_fetcher=fetcher,
            summary_json=Path("summary.json"),
        )

    messages = caplog.messages
    assert any(
        message.startswith(
            "Live pipeline: aborted on crate beta@0.1.0 (registry unknown) — 1/3"
        )
        for message in messages
    ), "the live pipeline names the crate it aborted on"
    summaries = [
        record
        for record in caplog.records
        if record.getMessage().startswith("Archive checks against")
    ]
    assert len(summaries) == 1, "the command emits the archive summary once"
    assert summaries[0].exc_info is None, "the caller reports the exception"
    report = summaries[0].getMessage()
    assert "- alpha 0.1.0: verified" in report, "earlier outcomes are reported"
    assert f"- beta 0.1.0: {failure.outcome}" in report, "the failing crate is reported"
    payload = json.loads((digest_rig.root / "summary.json").read_text(encoding="utf-8"))
    assert payload["status"] == "failed", "archive verification fails the whole run"
    beta = next(crate for crate in payload["crates"] if crate["crate"] == "beta")
    cargo_outcome = "published" if failure.outcome == "mismatch" else "failed"
    assert beta["outcome"] == cargo_outcome, "report Cargo's outcome separately"


def test_unavailable_snapshot_is_reported_before_cargo_runs(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The command records an unavailable archive when inspection fails."""

    def unavailable(*_args: object) -> typ.NoReturn:
        """Make the injected archive stamp fail before Cargo can run."""
        msg = "cannot inspect staged archive"
        raise ArchiveUnavailableError(msg)

    caplog.set_level(logging.ERROR)
    monkeypatch.setattr(publish_archive_check, "archive_stamp", unavailable)
    with pytest.raises(ArchiveUnavailableError, match="cannot inspect staged archive"):
        digest_rig.run(monkeypatch, live=True, expect_digests=digest_rig.digests_file())

    assert not digest_rig.cargo.crates_run("package"), "inspection precedes Cargo"
    assert "- alpha 0.1.0: unavailable" in caplog.text, "record the failed inspection"


def test_interrupt_reports_archive_results_already_recorded(
    digest_rig: PublishRig,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Interrupting the second crate still reports the first archive outcome."""

    def cargo(
        command: cabc.Sequence[str], *, cwd: Path | None = None, **_kwargs: object
    ) -> tuple[int, str, str]:
        """Interrupt the second package once the first crate is verified."""
        crate = None if cwd is None else cwd.name
        if crate == "beta" and tuple(command[:2]) == ("cargo", "package"):
            raise KeyboardInterrupt
        return digest_rig.cargo(command, cwd=cwd)

    caplog.set_level(logging.ERROR)
    with pytest.raises(KeyboardInterrupt):
        digest_rig.run(
            monkeypatch, expect_digests=digest_rig.digests_file(), command_runner=cargo
        )

    assert "- alpha 0.1.0: verified" in caplog.text, (
        "preserve the completed archive check"
    )
