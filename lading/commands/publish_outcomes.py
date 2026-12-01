"""Per-run publication outcome ledger for ``lading publish``.

A publish run reports progress as it goes, but the per-crate log lines alone
cannot answer what became of every planned crate once the run ends, especially
when a later crate aborts the pipeline. This module owns the evidence: one
:class:`CrateRecord` per planned crate, two phase results per record, and a
:class:`PublishLedger` that derives exactly one final outcome per crate.

The ledger is display and report data only. It never changes Cargo arguments,
exception types, or continuation behaviour; :mod:`lading.commands.publish`
instruments the pipeline and the run-level finalizer consumes the ledger.

Examples
--------
>>> from lading.commands.publish_outcomes import (
...     CrateOutcome, CrateRecord, PhaseResult, derive_outcome,
... )
>>> record = CrateRecord(crate=object(), publish=PhaseResult.SUCCEEDED)
>>> derive_outcome(record, live=True).value
'published'
"""

import collections.abc as cabc
import dataclasses as dc
import enum
import typing as typ

from lading.commands.publish_errors import PublishPreflightError

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.workspace import WorkspaceCrate

# Recorded for a phase left in progress by an interruption or an unexpected
# exception. The registry cannot be trusted when the invocation never reported
# its outcome, so the detail says so rather than implying a known target.
INTERRUPTED_DETAIL = "interrupted; registry state unknown"

type PhaseName = typ.Literal["package", "publish"]


class PhaseResult(enum.StrEnum):
    """The observed result of one per-crate cargo phase.

    Attributes
    ----------
    NOT_ATTEMPTED
        The phase has not started.
    IN_PROGRESS
        The phase is running; only an abort should leave a record in this
        state.
    SUCCEEDED
        Cargo exited zero.
    ALREADY_PUBLISHED
        Cargo reported that the crate version already exists in the registry.
    DOWNGRADED
        Cargo failed with an index miss that the dry-run override tolerates.
    FAILED
        The phase ended without a usable result.
    """

    NOT_ATTEMPTED = "not_attempted"
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    ALREADY_PUBLISHED = "already_published"
    DOWNGRADED = "downgraded"
    FAILED = "failed"


class CrateOutcome(enum.StrEnum):
    """The single final outcome derived for one planned crate.

    Attributes
    ----------
    PUBLISHED
        A live publish succeeded.
    DRY_RUN_OK
        A dry-run publish succeeded.
    ALREADY_PUBLISHED
        Cargo reported the crate version as already published.
    DRY_RUN_DOWNGRADED
        A dry-run phase failed with an index miss the override tolerates.
    FAILED
        A phase failed.
    NOT_ATTEMPTED
        No phase reached a publish attempt that could be classified.
    """

    PUBLISHED = "published"
    DRY_RUN_OK = "dry_run_ok"
    ALREADY_PUBLISHED = "already_published"
    DRY_RUN_DOWNGRADED = "dry_run_downgraded"
    FAILED = "failed"
    NOT_ATTEMPTED = "not_attempted"


@dc.dataclass(slots=True)
class CrateRecord:
    """Mutable evidence for one planned crate.

    Attributes
    ----------
    crate : WorkspaceCrate
        The planned crate this record describes.
    package : PhaseResult
        Result of the crate's ``cargo package`` phase.
    publish : PhaseResult
        Result of the crate's ``cargo publish`` phase.
    registry : str | None
        Registry reported by Cargo for a live success, otherwise :data:`None`.
    detail : str | None
        Failure detail, set when an abort converts an in-progress phase.
    """

    crate: WorkspaceCrate
    package: PhaseResult = PhaseResult.NOT_ATTEMPTED
    publish: PhaseResult = PhaseResult.NOT_ATTEMPTED
    registry: str | None = None
    detail: str | None = None


def crate_label(crate: WorkspaceCrate) -> str:
    """Return the ``name@version`` label used by logs and reports.

    Parameters
    ----------
    crate : WorkspaceCrate
        The crate to label.

    Returns
    -------
    str
        ``name@version``, for example ``ortho_l10n@0.10.0``.

    Examples
    --------
    >>> from types import SimpleNamespace
    >>> crate = SimpleNamespace(name="alpha", version="0.1.0")
    >>> crate_label(crate)
    'alpha@0.1.0'
    """
    return f"{crate.name}@{crate.version}"


def registry_label(registry: str | None) -> str:
    """Render the registry phrase used by logs and reports.

    Parameters
    ----------
    registry : str | None
        Registry name reported by Cargo, or :data:`None` when unknown.

    Returns
    -------
    str
        ``registry <name>``, or ``registry unknown`` when ``registry`` is
        :data:`None`.

    Examples
    --------
    >>> registry_label("crates-io")
    'registry crates-io'
    >>> registry_label(None)
    'registry unknown'
    """
    if registry is None:
        return "registry unknown"
    return f"registry {registry}"


def derive_outcome(record: CrateRecord, *, live: bool) -> CrateOutcome:
    """Derive the single final outcome for ``record``.

    Precedence is deliberate. A failed or unfinished phase dominates because a
    later phase cannot make an earlier failure untrue. An already-published
    publish is next, followed by tolerated dry-run downgrades, then publish
    success, then the not-attempted fallback. A dry-run crate that packaged but
    never reached its publish phase has no publish attempt to classify, so it
    is ``not_attempted`` rather than a success.

    Parameters
    ----------
    record : CrateRecord
        Per-crate phase evidence.
    live : bool
        Whether the run is a live publish, which distinguishes ``published``
        from ``dry_run_ok``.

    Returns
    -------
    CrateOutcome
        Exactly one outcome for the crate.

    Examples
    --------
    >>> record = CrateRecord(crate=object(), publish=PhaseResult.SUCCEEDED)
    >>> derive_outcome(record, live=False).value
    'dry_run_ok'
    >>> record.publish = PhaseResult.ALREADY_PUBLISHED
    >>> derive_outcome(record, live=True).value
    'already_published'
    """
    phases = (record.package, record.publish)
    if PhaseResult.FAILED in phases or PhaseResult.IN_PROGRESS in phases:
        return CrateOutcome.FAILED
    if record.publish is PhaseResult.ALREADY_PUBLISHED:
        return CrateOutcome.ALREADY_PUBLISHED
    if PhaseResult.DOWNGRADED in phases:
        return CrateOutcome.DRY_RUN_DOWNGRADED
    if record.publish is PhaseResult.SUCCEEDED:
        return CrateOutcome.PUBLISHED if live else CrateOutcome.DRY_RUN_OK
    return CrateOutcome.NOT_ATTEMPTED


class PublishLedger:
    """Record phase evidence for every crate in one publication plan.

    The ledger is owned by :func:`lading.commands.publish.run`, passed to the
    pipeline for recording, and read once by the run-level finalizer. Records
    are kept in plan order so logs and reports are deterministic.

    Parameters
    ----------
    live : bool
        Whether the run publishes for real rather than dry-running.
    crates : cabc.Iterable[WorkspaceCrate]
        Planned publishable crates, in publication order.

    Examples
    --------
    >>> from types import SimpleNamespace
    >>> crate = SimpleNamespace(name="alpha", version="0.1.0")
    >>> ledger = PublishLedger(live=True, crates=[crate])
    >>> ledger.begin_phase(crate, "publish")
    >>> ledger.complete_phase(crate, "publish", PhaseResult.SUCCEEDED)
    >>> ledger.final_outcomes()[0].value
    'published'
    """

    __slots__ = ("_by_name", "live", "records")

    def __init__(self, *, live: bool, crates: cabc.Iterable[WorkspaceCrate]) -> None:
        """Create one unattempted record per planned crate, in plan order."""
        self.live = live
        self.records: tuple[CrateRecord, ...] = tuple(
            CrateRecord(crate=crate) for crate in crates
        )
        self._by_name = {record.crate.name: record for record in self.records}

    def _record(self, crate: WorkspaceCrate) -> CrateRecord:
        """Return the record for ``crate``, rejecting crates outside the plan."""
        try:
            return self._by_name[crate.name]
        except KeyError as exc:
            message = (
                f"crate {crate.name!r} is not part of this publication plan; "
                "the outcome ledger cannot record it"
            )
            raise ValueError(message) from exc

    def begin_phase(self, crate: WorkspaceCrate, phase: PhaseName) -> None:
        """Mark ``phase`` as in progress for ``crate``.

        Calling this before the helper runs attributes pre-spawn failures, such
        as a missing staged crate root, to the crate currently being attempted.

        Parameters
        ----------
        crate : WorkspaceCrate
            The crate whose phase is starting.
        phase : PhaseName
            ``package`` or ``publish``.
        """
        record = self._record(crate)
        _set_phase(record, phase, PhaseResult.IN_PROGRESS)

    def complete_phase(
        self,
        crate: WorkspaceCrate,
        phase: PhaseName,
        result: PhaseResult,
        *,
        registry: str | None = None,
    ) -> None:
        """Record the result of a phase that returned normally.

        Parameters
        ----------
        crate : WorkspaceCrate
            The crate whose phase completed.
        phase : PhaseName
            ``package`` or ``publish``.
        result : PhaseResult
            The observed phase result.
        registry : str | None
            Registry reported by Cargo for a live publish success. Ignored for
            the package phase and for results that did not publish.
        """
        record = self._record(crate)
        _set_phase(record, phase, result)
        if phase == "publish" and result is PhaseResult.SUCCEEDED:
            record.registry = registry

    def abort(
        self, error: BaseException, *, redact: cabc.Callable[[str], str] = str
    ) -> None:
        """Convert every in-progress phase to failed and record a detail.

        Parameters
        ----------
        error : BaseException
            The exception that ended the run. A
            :class:`~lading.commands.publish_errors.PublishPreflightError`
            contributes its message; an interruption or unexpected exception
            records :data:`INTERRUPTED_DETAIL` instead, because the phase never
            reported a trustworthy registry state.
        """
        detail = (
            redact(str(error))
            if isinstance(error, PublishPreflightError)
            else INTERRUPTED_DETAIL
        )
        for record in self.records:
            interrupted = False
            if record.package is PhaseResult.IN_PROGRESS:
                record.package = PhaseResult.FAILED
                interrupted = True
            if record.publish is PhaseResult.IN_PROGRESS:
                record.publish = PhaseResult.FAILED
                interrupted = True
            if interrupted:
                record.detail = detail

    def final_outcomes(self) -> tuple[CrateOutcome, ...]:
        """Return one final outcome per record, in plan order.

        Returns
        -------
        tuple[CrateOutcome, ...]
            Outcomes aligned with :attr:`records`.
        """
        return tuple(derive_outcome(record, live=self.live) for record in self.records)


def _set_phase(record: CrateRecord, phase: PhaseName, result: PhaseResult) -> None:
    """Assign ``result`` to the named phase field on ``record``."""
    if phase == "package":
        record.package = result
    else:
        record.publish = result


__all__ = [
    "INTERRUPTED_DETAIL",
    "CrateOutcome",
    "CrateRecord",
    "PhaseName",
    "PhaseResult",
    "PublishLedger",
    "crate_label",
    "derive_outcome",
    "registry_label",
]
