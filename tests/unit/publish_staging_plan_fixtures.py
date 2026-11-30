"""Shared plan construction for the ``publish.stage_exclude`` tests.

The copy-filter tests and the manifest-protection tests both need the same
workspace: one publishable crate, one crate skipped by its manifest, and one
skipped by configuration. Building it in one place keeps each test module
focused on the behaviour it checks rather than on fixture assembly.
"""

from pathlib import Path

from lading.commands import (
    publish,
    publish_plan,
    publish_stage_exclude,
    publish_staging,
)
from tests.unit.conftest import PreparationFixtures, _CrateSpec


def metric_plan(fixtures: PreparationFixtures) -> publish_plan.PublishPlan:
    """Return a one-crate plan for the staging metric tests."""
    root = fixtures.tmp_path / "workspace"
    root.mkdir()
    crate = fixtures.make_crate(root, "alpha")
    workspace = fixtures.make_workspace(root, crate)
    return publish.plan_publication(workspace, fixtures.make_config())


def staging_options(
    fixtures: PreparationFixtures,
    *,
    cleanup: bool = True,
    build_directory: Path | None = None,
) -> publish.PublishOptions:
    """Return staging options rooted in the fixture's build directory."""
    return publish.PublishOptions(
        build_directory=build_directory or fixtures.tmp_path / "build",
        cleanup=cleanup,
    )


def _plan_with_roles(fixtures: PreparationFixtures) -> publish_plan.PublishPlan:
    """Return a plan with a publishable, manifest-skipped, and config-skipped crate."""
    root = fixtures.tmp_path / "workspace"
    root.mkdir()
    (root / "Cargo.toml").write_text("[workspace]\n", encoding="utf-8")
    publishable = fixtures.make_crate(root, "alpha")
    manifest_skipped = fixtures.make_crate(root, "beta", _CrateSpec(publish=False))
    configuration_skipped = fixtures.make_crate(root, "gamma")
    workspace = fixtures.make_workspace(
        root, publishable, manifest_skipped, configuration_skipped
    )
    return publish.plan_publication(workspace, fixtures.make_config(exclude=("gamma",)))


def validation_rejects(
    plan: publish_plan.PublishPlan,
    patterns: tuple[str, ...],
    *,
    preserve_symlinks: bool = False,
) -> bool:
    """Return whether the pre-copy check refuses ``patterns``."""
    try:
        publish_stage_exclude._validate_stage_exclude(
            plan, patterns, preserve_symlinks=preserve_symlinks
        )
    except publish_staging.PublishPreparationError:
        return True
    return False
