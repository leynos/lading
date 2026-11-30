"""Shared factories for publish outcome report tests."""

import collections.abc as cabc
from pathlib import Path

from lading.commands import publish_outcomes
from lading.commands.publish_outcomes import PhaseResult
from lading.commands.publish_plan import PublishPlan
from lading.workspace import WorkspaceCrate

__all__ = ["ledger_with_outcomes", "make_crate", "make_plan", "summary_case"]


def make_crate(
    name: str, version: str = "0.1.0", *, publish: bool = True
) -> WorkspaceCrate:
    """Return a workspace crate without touching the filesystem."""
    root = Path("/workspace") / name
    return WorkspaceCrate(
        name=name,
        version=version,
        manifest_path=root / "Cargo.toml",
        root_path=root,
        publish=publish,
        readme_is_workspace=False,
        dependencies=(),
    )


def make_plan(
    publishable: cabc.Sequence[WorkspaceCrate],
    *,
    skipped_manifest: cabc.Sequence[WorkspaceCrate] = (),
    skipped_configuration: cabc.Sequence[WorkspaceCrate] = (),
) -> PublishPlan:
    """Return a publication plan with the supplied crate groups."""
    return PublishPlan(
        workspace_root=Path("/workspace"),
        publishable=tuple(publishable),
        skipped_manifest=tuple(skipped_manifest),
        skipped_configuration=tuple(skipped_configuration),
    )


def ledger_with_outcomes(
    plan: PublishPlan,
    phases: cabc.Sequence[tuple[PhaseResult, PhaseResult]],
    *,
    live: bool = False,
) -> publish_outcomes.PublishLedger:
    """Build a ledger whose records carry the supplied phase results."""
    ledger = publish_outcomes.PublishLedger(live=live, crates=plan.publishable)
    for record, (package, publish) in zip(ledger.records, phases, strict=True):
        record.package = package
        record.publish = publish
    return ledger


def summary_case(
    *, live: bool = False
) -> tuple[PublishPlan, publish_outcomes.PublishLedger]:
    """Return a plan with one crate in each interesting outcome group."""
    plan = make_plan(
        [
            make_crate("alpha"),
            make_crate("beta"),
            make_crate("gamma"),
            make_crate("delta"),
        ],
        skipped_manifest=[make_crate("skipped_manifest")],
        skipped_configuration=[make_crate("skipped_configuration")],
    )
    ledger = ledger_with_outcomes(
        plan,
        [
            (PhaseResult.SUCCEEDED, PhaseResult.SUCCEEDED),
            (PhaseResult.SUCCEEDED, PhaseResult.ALREADY_PUBLISHED),
            (PhaseResult.SUCCEEDED, PhaseResult.FAILED),
            (PhaseResult.SUCCEEDED, PhaseResult.NOT_ATTEMPTED),
        ],
        live=live,
    )
    ledger.records[2].detail = "cargo publish failed"
    return plan, ledger
