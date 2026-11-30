"""Staging-boundary tests for ``publish.stage_exclude`` (issue #262).

The boundary applies the default exclusion, records the patterns it actually
used, refuses spellings and patterns it cannot honour before creating a
directory, and warns when a live publish loses ``.git``. The copy filter
itself is covered by :mod:`tests.unit.test_publish_staging_exclusions`.
"""

import collections.abc as cabc
import contextlib
import logging
import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish, publish_plan, publish_staging, publish_staging_tree
from tests.unit.publish_staging_plan_fixtures import _plan_with_roles

if typ.TYPE_CHECKING:
    from syrupy.assertion import SnapshotAssertion

    from tests.unit.conftest import PreparationFixtures


@contextlib.contextmanager
def _stage_capturing_logs(
    plan: publish_plan.PublishPlan,
    options: publish.PublishOptions,
    caplog: pytest.LogCaptureFixture,
    *,
    stage_exclude: cabc.Sequence[str],
) -> cabc.Generator[publish_staging.StagedWorkspace]:
    """Stage ``plan`` under log capture and yield the staged workspace."""
    with (
        # DEBUG keeps every record the staging module emits, so a caller's
        # assertion decides which level mattered.
        caplog.at_level(logging.DEBUG, logger=publish_staging_tree.__name__),
        publish_staging.staged_workspace(
            plan, options=options, stage_exclude=stage_exclude
        ) as staged,
    ):
        yield staged


def test_staged_workspace_omits_git_by_default(
    preparation_fixtures: PreparationFixtures,
    tmp_path: Path,
) -> None:
    """Staging applies the default exclusion when no pattern is supplied."""
    plan = _plan_with_roles(preparation_fixtures)
    (plan.workspace_root / ".git").mkdir()
    (plan.workspace_root / ".git" / "config").write_text("", encoding="utf-8")
    (plan.workspace_root / "target").mkdir()
    (plan.workspace_root / "target" / "artifact").write_text("", encoding="utf-8")
    options = publish.PublishOptions(build_directory=tmp_path / "staging")

    with publish_staging.staged_workspace(plan, options=options) as staged:
        assert not (staged.staging_root / ".git").exists(), (
            "default staging must omit .git"
        )
        assert (staged.staging_root / "target" / "artifact").is_file(), (
            "default staging must retain target/"
        )


def test_staging_logs_the_effective_exclusions(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The exclusion actually applied is recorded when staging begins."""
    plan = _plan_with_roles(preparation_fixtures)
    options = publish.PublishOptions(
        build_directory=preparation_fixtures.tmp_path / "staging"
    )
    with _stage_capturing_logs(plan, options, caplog, stage_exclude=("venv",)):
        pass

    assert "Staging workspace with stage_exclude=('venv',)" in caplog.text, (
        "the log must name the patterns that shaped the staged tree"
    )


def test_staged_workspace_strips_a_trailing_slash(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A programmatic caller may spell a directory the way a file is spelled."""
    plan = _plan_with_roles(preparation_fixtures)
    target = plan.workspace_root / "target"
    target.mkdir()
    (target / "artifact").write_text("", encoding="utf-8")
    options = publish.PublishOptions(
        build_directory=preparation_fixtures.tmp_path / "staging"
    )
    with _stage_capturing_logs(
        plan, options, caplog, stage_exclude=("target/",)
    ) as staged:
        # Checked inside the block: cleanup removes the tree on exit, so a
        # later absence assertion would hold whether or not the copy honoured
        # the pattern.
        assert not (staged.staging_root / "target").exists(), (
            "a trailing slash must be stripped before the pattern is matched"
        )
    assert "stage_exclude=('target',)" in caplog.text, (
        "the log must name the normalized pattern rather than the raw spelling"
    )


def _staging_rejection(
    fixtures: PreparationFixtures,
    *,
    stage_exclude: cabc.Sequence[str],
) -> str:
    """Stage with an unusable pattern and return the rejection message."""
    plan = _plan_with_roles(fixtures)
    build_directory = fixtures.tmp_path / "staging"
    with (
        pytest.raises(publish_staging.PublishPreparationError) as excinfo,
        publish_staging.staged_workspace(
            plan,
            options=publish.PublishOptions(build_directory=build_directory),
            stage_exclude=stage_exclude,
        ),
    ):
        pass

    # Every rejection must happen before staging creates a directory, so the
    # invariant is asserted with the setup that makes it observable.
    assert not build_directory.exists(), (
        "an unusable pattern must not create a staging directory"
    )
    return str(excinfo.value)


@pytest.mark.parametrize(
    ("stage_exclude", "expected_fragment"),
    [
        pytest.param(
            ("./target",),
            "publish.stage_exclude[0] must not contain '.'",
            id="current_directory",
        ),
        pytest.param(
            ("/target",),
            "publish.stage_exclude[0] must be relative",
            id="absolute",
        ),
        pytest.param(
            ("crates//venv",),
            "publish.stage_exclude[0] must not contain '.'",
            id="empty_segment",
        ),
        pytest.param(
            ("!keep",),
            "publish.stage_exclude[0] must not start with '!'",
            id="negation",
        ),
    ],
)
def test_staged_workspace_rejects_unusable_patterns(
    preparation_fixtures: PreparationFixtures,
    stage_exclude: tuple[str, ...],
    expected_fragment: str,
) -> None:
    """The staging boundary applies the same spelling rules as the file."""
    message = _staging_rejection(preparation_fixtures, stage_exclude=stage_exclude)

    assert expected_fragment in message, (
        "the rejection must name the pattern's position and the reason"
    )


@pytest.mark.parametrize(
    ("stage_exclude", "should_warn"),
    [((".git",), True), ((), False)],
    ids=("excludes-git", "keeps-git"),
)
def test_live_publish_warns_only_when_git_is_excluded(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
    stage_exclude: tuple[str, ...],
    *,
    should_warn: bool,
) -> None:
    """An irreversible upload without a checkout is flagged before copying."""
    plan = _plan_with_roles(preparation_fixtures)
    options = publish.PublishOptions(
        build_directory=preparation_fixtures.tmp_path / "staging", live=True
    )
    with _stage_capturing_logs(plan, options, caplog, stage_exclude=stage_exclude):
        pass

    assert (".gitignore" in caplog.text) is should_warn, (
        "the warning must appear exactly when the upload loses gitignore selection"
    )


def test_live_publish_warning_message_is_pinned(
    preparation_fixtures: PreparationFixtures,
    caplog: pytest.LogCaptureFixture,
    snapshot: SnapshotAssertion,
) -> None:
    """The warning an operator acts on keeps its exact wording."""
    plan = _plan_with_roles(preparation_fixtures)
    options = publish.PublishOptions(
        build_directory=preparation_fixtures.tmp_path / "staging", live=True
    )
    with _stage_capturing_logs(plan, options, caplog, stage_exclude=(".git",)):
        pass

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and record.name == publish_staging_tree.__name__
    ]
    assert len(warnings) == 1, "exactly one live-publish warning must be logged"
    assert warnings[0] == snapshot, (
        "the live-publish warning must match the locked snapshot"
    )


def test_staged_workspace_rejects_a_bare_string(
    preparation_fixtures: PreparationFixtures,
) -> None:
    """A caller passing one pattern rather than a list is refused, not split."""
    message = _staging_rejection(preparation_fixtures, stage_exclude="target")

    assert "not a single string" in message, (
        "the boundary must report the same rejection as the policy module"
    )
