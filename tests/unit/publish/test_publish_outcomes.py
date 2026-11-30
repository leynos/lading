"""Unit and property tests for the publish outcome ledger."""

import typing as typ
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lading.commands.publish_errors import PublishError, PublishPreflightError
from lading.commands.publish_outcomes import (
    INTERRUPTED_DETAIL,
    CrateOutcome,
    CrateRecord,
    PhaseName,
    PhaseResult,
    PublishLedger,
    crate_label,
    derive_outcome,
    registry_label,
)
from lading.workspace import WorkspaceCrate

_NAMES = st.from_regex(r"[A-Za-z_][A-Za-z0-9_-]*", fullmatch=True)
_VERSIONS = st.from_regex(r"[0-9]+\.[0-9]+\.[0-9]+", fullmatch=True)
_PHASE_RESULTS = st.sampled_from(list(PhaseResult))


def _crate(name: str, version: str = "0.1.0") -> WorkspaceCrate:
    """Return a workspace crate without touching the filesystem."""
    root = Path("/workspace") / name
    return WorkspaceCrate(
        name=name,
        version=version,
        manifest_path=root / "Cargo.toml",
        root_path=root,
        publish=True,
        readme_is_workspace=False,
        dependencies=(),
    )


def test_ledger_initialises_records_in_plan_order() -> None:
    """Records follow the plan and start with both phases unattempted."""
    crates = [_crate("alpha"), _crate("beta"), _crate("gamma")]

    ledger = PublishLedger(live=False, crates=crates)

    assert [record.crate for record in ledger.records] == crates, (
        "the ledger must preserve publication order"
    )
    assert {(record.package, record.publish) for record in ledger.records} == {
        (PhaseResult.NOT_ATTEMPTED, PhaseResult.NOT_ATTEMPTED)
    }, "a fresh ledger must not claim any phase was attempted"


def test_begin_and_complete_phase_record_the_attempt() -> None:
    """A phase is visible as in progress before its result arrives."""
    crate = _crate("alpha")
    ledger = PublishLedger(live=True, crates=[crate])

    ledger.begin_phase(crate, "publish")

    assert ledger.records[0].publish is PhaseResult.IN_PROGRESS, (
        "begin_phase must attribute pre-spawn failures to the current crate"
    )

    ledger.complete_phase(crate, "publish", PhaseResult.SUCCEEDED, registry="crates-io")

    record = ledger.records[0]
    assert record.publish is PhaseResult.SUCCEEDED, (
        "complete_phase must replace the in-progress marker"
    )
    assert record.registry == "crates-io", (
        "a live publish success must retain the observed registry"
    )


def test_registry_is_only_recorded_for_publish_success() -> None:
    """Packaging and non-success publish results cannot claim a registry."""
    crate = _crate("alpha")
    ledger = PublishLedger(live=True, crates=[crate])

    ledger.complete_phase(crate, "package", PhaseResult.SUCCEEDED, registry="odd")
    ledger.complete_phase(
        crate, "publish", PhaseResult.ALREADY_PUBLISHED, registry="crates-io"
    )

    assert ledger.records[0].registry is None, (
        "only a successful publish may record a registry"
    )


@pytest.mark.parametrize(
    "phase",
    [pytest.param("package", id="package"), pytest.param("publish", id="publish")],
)
def test_abort_converts_in_progress_phase_to_failed(phase: PhaseName) -> None:
    """An interrupted phase becomes failed and carries the interrupted detail."""
    crate = _crate("alpha")
    ledger = PublishLedger(live=True, crates=[crate])
    ledger.begin_phase(crate, phase)

    ledger.abort(KeyboardInterrupt())

    record = ledger.records[0]
    assert getattr(record, phase) is PhaseResult.FAILED, (
        "abort must not leave a phase looking unfinished"
    )
    assert record.detail == INTERRUPTED_DETAIL, (
        "an interruption must not claim a trustworthy registry state"
    )


def test_abort_records_publish_error_message() -> None:
    """A publish failure keeps its operator-facing message as the detail."""
    crate = _crate("alpha")
    ledger = PublishLedger(live=True, crates=[crate])
    ledger.begin_phase(crate, "publish")
    error = PublishError("cargo publish failed for crate alpha@0.1.0")

    ledger.abort(error)

    assert ledger.records[0].detail == str(error), (
        "a publish error must keep its message in the summary detail"
    )


def test_abort_records_interrupted_detail_for_unexpected_errors() -> None:
    """An unexpected exception cannot attest to the registry state."""
    crate = _crate("alpha")
    ledger = PublishLedger(live=True, crates=[crate])
    ledger.begin_phase(crate, "package")

    ledger.abort(RuntimeError("unexpected"))

    assert ledger.records[0].detail == INTERRUPTED_DETAIL, (
        "an unexpected failure must use the interrupted detail"
    )


def test_abort_leaves_completed_and_unattempted_phases_alone() -> None:
    """Only in-progress phases are rewritten by an abort."""
    alpha = _crate("alpha")
    beta = _crate("beta")
    ledger = PublishLedger(live=True, crates=[alpha, beta])
    ledger.complete_phase(alpha, "publish", PhaseResult.SUCCEEDED)
    ledger.begin_phase(beta, "package")

    ledger.abort(PublishPreflightError("staging failed"))

    alpha_record, beta_record = ledger.records
    assert (alpha_record.package, alpha_record.publish) == (
        PhaseResult.NOT_ATTEMPTED,
        PhaseResult.SUCCEEDED,
    ), "a completed success must survive an abort"
    assert alpha_record.detail is None, (
        "a crate with no in-progress phase has no abort detail"
    )
    assert beta_record.package is PhaseResult.FAILED, (
        "the interrupted crate must be marked failed"
    )
    assert beta_record.detail == "staging failed", (
        "the abort detail must carry the preflight message"
    )


def test_ledger_rejects_a_crate_outside_the_plan() -> None:
    """Recording evidence for an unplanned crate is a programming error."""
    ledger = PublishLedger(live=True, crates=[_crate("alpha")])

    with pytest.raises(ValueError, match="not part of this publication plan"):
        ledger.begin_phase(_crate("beta"), "package")


class _OutcomeCase(typ.NamedTuple):
    """Phase evidence and the outcome it must yield."""

    package: PhaseResult
    publish: PhaseResult
    live: bool
    expected: CrateOutcome


_OUTCOME_CASES = (
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.FAILED,
            publish=PhaseResult.SUCCEEDED,
            live=True,
            expected=CrateOutcome.FAILED,
        ),
        id="failed-package-dominates",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.FAILED,
            live=True,
            expected=CrateOutcome.FAILED,
        ),
        id="failed-publish",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.ALREADY_PUBLISHED,
            live=True,
            expected=CrateOutcome.ALREADY_PUBLISHED,
        ),
        id="already-published",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.DOWNGRADED,
            publish=PhaseResult.SUCCEEDED,
            live=False,
            expected=CrateOutcome.DRY_RUN_DOWNGRADED,
        ),
        id="downgraded-package",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.DOWNGRADED,
            live=False,
            expected=CrateOutcome.DRY_RUN_DOWNGRADED,
        ),
        id="downgraded-publish",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.SUCCEEDED,
            live=True,
            expected=CrateOutcome.PUBLISHED,
        ),
        id="live-success",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.SUCCEEDED,
            live=False,
            expected=CrateOutcome.DRY_RUN_OK,
        ),
        id="dry-run-success",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.SUCCEEDED,
            publish=PhaseResult.NOT_ATTEMPTED,
            live=False,
            expected=CrateOutcome.NOT_ATTEMPTED,
        ),
        id="packaged-only",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.NOT_ATTEMPTED,
            publish=PhaseResult.NOT_ATTEMPTED,
            live=True,
            expected=CrateOutcome.NOT_ATTEMPTED,
        ),
        id="never-attempted",
    ),
    pytest.param(
        _OutcomeCase(
            package=PhaseResult.IN_PROGRESS,
            publish=PhaseResult.NOT_ATTEMPTED,
            live=True,
            expected=CrateOutcome.FAILED,
        ),
        id="unfinished-phase-is-not-success",
    ),
)


@pytest.mark.parametrize("case", _OUTCOME_CASES)
def test_derive_outcome_precedence(case: _OutcomeCase) -> None:
    """The final outcome follows the documented precedence exactly."""
    record = CrateRecord(
        crate=_crate("alpha"),
        package=case.package,
        publish=case.publish,
    )

    assert derive_outcome(record, live=case.live) is case.expected, (
        f"{case.package=} {case.publish=} live={case.live} produced the wrong outcome"
    )


def test_crate_label_uses_name_at_version() -> None:
    """Crate labels are ``name@version`` without surrounding spaces."""
    assert crate_label(_crate("ortho_l10n", "0.10.0")) == "ortho_l10n@0.10.0", (
        "the label must combine name and version with @"
    )


def test_registry_label_is_explicit_about_unknown() -> None:
    """Registry labels never guess a target."""
    assert registry_label("crates-io") == "registry crates-io", (
        "a known registry must be named"
    )
    assert registry_label(None) == "registry unknown", (
        "an unknown registry must be explicit"
    )


@given(
    names=st.lists(_NAMES, min_size=1, max_size=5, unique=True),
    version=_VERSIONS,
    results=st.lists(_PHASE_RESULTS, min_size=10, max_size=10),
    live=st.booleans(),
)
@settings(max_examples=80)
def test_every_planned_crate_has_exactly_one_outcome(
    names: list[str],
    version: str,
    results: list[PhaseResult],
    *,
    live: bool,
) -> None:
    """Any sequence of phase results still yields one outcome per crate."""
    crates = [_crate(name, version) for name in names]
    ledger = PublishLedger(live=live, crates=crates)
    for record, package, publish in zip(
        ledger.records, results[::2], results[1::2], strict=False
    ):
        record.package = package
        record.publish = publish

    outcomes = ledger.final_outcomes()

    assert len(outcomes) == len(crates), (
        "the ledger must report exactly one outcome per planned crate"
    )
    assert all(isinstance(outcome, CrateOutcome) for outcome in outcomes), (
        "every derived outcome must belong to the CrateOutcome enumeration"
    )
