"""Tests for the release-provenance policy and its metric accounting."""

import collections.abc as cabc
import logging
from pathlib import Path

import pytest

from lading.commands import publish_provenance
from lading.commands.publish_errors import PublishProvenanceError
from lading.commands.publish_provenance_repository import GitOperationalError
from lading.utils import metrics

from .provenance_doubles import (
    HEAD_OID,
    OTHER_OID,
    RELEASE_TAG,
    ProvenanceRepositoryDouble,
    RepositoryOptions,
    make_provenance_repository,
)
from .provenance_workspace_doubles import (
    logged_messages,
    make_provenance_config,
    make_provenance_crate,
    run_crate_version_check,
    run_provenance_check,
)


@pytest.fixture(autouse=True)
def _isolated_metrics() -> cabc.Generator[None]:
    """Clear the process metrics registry around each test."""
    metrics.reset()
    yield
    metrics.reset()


def test_verify_logs_the_verified_tag_commit_and_remote(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A successful check reports the tag, the commit, and the remote it proved."""
    caplog.set_level(logging.INFO)

    run_provenance_check(tmp_path, make_provenance_repository())

    logged = logged_messages(caplog)
    assert f"release tag '{RELEASE_TAG}' points at HEAD ({HEAD_OID})" in logged, (
        "the log must name the tag and the commit at HEAD"
    )
    assert f"remote 'origin' has release tag '{RELEASE_TAG}' at {HEAD_OID}" in logged, (
        "the log must name the remote and the commit it carries"
    )
    assert "Release provenance verified" in logged, (
        "the log must carry a final verification summary"
    )


def test_crate_check_records_a_passed_metric(tmp_path: Path) -> None:
    """The advisory crate check records its own outcome."""
    run_crate_version_check(tmp_path)

    recorded = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="crate_versions", outcome="passed"
    )
    assert recorded == 1, "the crate check must record one passed outcome"


def test_verify_records_one_passed_metric_per_check(tmp_path: Path) -> None:
    """Each started tag-side check records exactly one counter."""
    run_provenance_check(tmp_path, make_provenance_repository())

    for check in (
        publish_provenance.CHECK_RELEASE_VERSION,
        publish_provenance.CHECK_LOCAL_TAG,
        publish_provenance.CHECK_REMOTE_TAG,
    ):
        recorded = metrics.counter_value(
            publish_provenance.PROVENANCE_METRIC, check=check, outcome="passed"
        )
        assert recorded == 1, f"{check} must record exactly one passed outcome"


@pytest.mark.parametrize(
    ("repository_options", "expected"),
    [
        ({"local_tag_name": None}, "does not exist"),
        ({"valid_ref": False}, "is not a valid Git tag"),
        ({"tag_oid": None}, "does not resolve to a commit"),
        ({"head_oid": None}, "could not resolve HEAD"),
        ({"tag_oid": OTHER_OID}, "points at " + OTHER_OID),
        ({"remote_oid": None}, "was not found on remote 'origin'"),
        ({"remote_oid": OTHER_OID}, "names commit " + OTHER_OID),
        ({"configured_remotes": set()}, "is not a remote configured"),
    ],
    ids=[
        "missing-tag",
        "invalid-tag-name",
        "tag-not-a-commit",
        "head-unresolvable",
        "tag-elsewhere",
        "remote-missing-tag",
        "remote-different-commit",
        "remote-not-configured",
    ],
)
def test_verify_fails_with_the_evidence_it_has(
    tmp_path: Path,
    repository_options: RepositoryOptions,
    expected: str,
) -> None:
    """Every refusal names the checked artefact and the problem found."""
    repository = make_provenance_repository(**repository_options)

    with pytest.raises(PublishProvenanceError, match=expected):
        run_provenance_check(tmp_path, repository)


def test_verify_records_a_failed_outcome_for_a_refused_check(tmp_path: Path) -> None:
    """A refused local tag records the failure and stops before the remote probe."""
    repository = make_provenance_repository(local_tag_name=None)

    with pytest.raises(PublishProvenanceError):
        run_provenance_check(tmp_path, repository)

    failed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="local_tag", outcome="failed"
    )
    assert failed == 1, "the refused local check must record one failure"
    untouched = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="remote_tag", outcome="passed"
    )
    assert untouched == 0, "the remote probe must not run after a refusal"
    assert ("remote_tag_oid", ("origin", RELEASE_TAG)) not in repository.calls, (
        "no remote evidence may be requested after a refusal"
    )


def test_verify_translates_an_operational_failure(tmp_path: Path) -> None:
    """A Git failure becomes a provenance failure recorded with an error outcome."""
    repository = make_provenance_repository()
    repository.raise_for["remote_tag_oid"] = GitOperationalError("remote unreachable")

    with pytest.raises(PublishProvenanceError, match="could not complete"):
        run_provenance_check(tmp_path, repository)

    errors = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="remote_tag", outcome="error"
    )
    assert errors == 1, "an operational failure must record an error outcome"
    passed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="local_tag", outcome="passed"
    )
    assert passed == 1, "checks that completed keep their passed outcome"


def test_verify_warns_about_crates_off_the_release_version(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Crate-version mismatches are reported per crate and never raised."""
    caplog.set_level(logging.INFO)
    crates = (
        make_provenance_crate(tmp_path, "alpha"),
        make_provenance_crate(tmp_path, "beta", "0.2.0"),
    )

    run_crate_version_check(tmp_path, crates=crates)

    logged = logged_messages(caplog)
    assert "crate 'beta' carries version 0.2.0" in logged, (
        "each mismatched crate must be named with its version"
    )
    assert "crate 'alpha' carries version" not in logged, (
        "a matching crate must not be reported"
    )
    assert "1 of 2 publishable crate(s)" in logged, "a summary must count the mismatch"
    warning = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="crate_versions", outcome="warning"
    )
    assert warning == 1, "a mismatch must record a warning outcome"


def test_verify_skips_unpublishable_and_excluded_crates(tmp_path: Path) -> None:
    """Only manifest-eligible, unexcluded crates are compared."""
    crates = (
        make_provenance_crate(tmp_path, "alpha"),
        make_provenance_crate(tmp_path, "beta", "0.2.0", publish=False),
        make_provenance_crate(tmp_path, "gamma", "0.3.0"),
    )

    run_crate_version_check(
        tmp_path,
        crates=crates,
        configuration=make_provenance_config(exclude=("gamma",)),
    )

    passed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="crate_versions", outcome="passed"
    )
    assert passed == 1, "excluded and non-publishable crates must not be compared"


def test_recorded_check_reports_an_interruption_as_error() -> None:
    """A check stopped before it reaches a verdict is not counted as a pass."""
    from lading.commands import publish_provenance_checks as checks

    with (
        pytest.raises(KeyboardInterrupt),
        checks.recorded_check("probe"),
    ):
        raise KeyboardInterrupt

    errors = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="probe", outcome="error"
    )
    passed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="probe", outcome="passed"
    )
    assert errors == 1, "an interrupted check must record an error outcome"
    assert passed == 0, "an interrupted check must not record a pass"


def test_confirm_verified_head_translates_an_operational_failure(
    tmp_path: Path,
) -> None:
    """A Git failure during the guard surfaces as a provenance failure."""
    repository = make_provenance_repository()
    repository.raise_for["resolve_commit"] = GitOperationalError("repository broken")

    with pytest.raises(PublishProvenanceError, match="could not complete"):
        publish_provenance.confirm_verified_head(repository, HEAD_OID)

    errors = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="head_stable", outcome="error"
    )
    assert errors == 1, "the guard's Git failure must record an error outcome"


def test_confirm_verified_head_accepts_an_unchanged_head(tmp_path: Path) -> None:
    """The guard passes when HEAD still names the verified commit."""
    repository = make_provenance_repository()

    publish_provenance.confirm_verified_head(repository, HEAD_OID)

    passed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="head_stable", outcome="passed"
    )
    assert passed == 1, "an unchanged HEAD must record one passed outcome"


@pytest.mark.parametrize(
    "moved_to",
    [None, OTHER_OID],
    ids=["unresolvable", "different-commit"],
)
def test_confirm_verified_head_refuses_a_moved_head(
    tmp_path: Path, moved_to: str | None
) -> None:
    """A pre-flight that moves HEAD must not publish a different commit."""
    repository = make_provenance_repository(head_oid=moved_to)

    with pytest.raises(PublishProvenanceError, match="HEAD moved"):
        publish_provenance.confirm_verified_head(repository, HEAD_OID)

    failed = metrics.counter_value(
        publish_provenance.PROVENANCE_METRIC, check="head_stable", outcome="failed"
    )
    assert failed == 1, "a moved HEAD must record one failed outcome"


def test_verify_uses_the_configured_tag_pattern_and_remote(tmp_path: Path) -> None:
    """Configuration decides which tag is proved and which remote carries it."""
    repository = ProvenanceRepositoryDouble(
        local_tag_name="refs/tags/release/0.1.0",
        commits={"refs/tags/release/0.1.0": HEAD_OID, "HEAD": HEAD_OID},
        remote={("upstream", "release/0.1.0"): HEAD_OID},
        configured_remotes={"upstream"},
    )

    run_provenance_check(
        tmp_path,
        repository,
        configuration=make_provenance_config(
            tag_pattern="release/{version}", remote="upstream"
        ),
    )

    assert repository.calls[1] == ("find_local_tag", ("release/0.1.0",)), (
        "the rendered tag must be looked up locally"
    )
    assert ("remote_tag_oid", ("upstream", "release/0.1.0")) in repository.calls, (
        "the configured remote must be probed for the rendered tag"
    )
