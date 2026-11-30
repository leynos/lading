"""Tests for the late missing-token hint in the live publish pipeline."""

import dataclasses as dc
import typing as typ

import pytest

from lading.commands import publish, publish_pipeline, publish_staging
from lading.commands.publish_errors import PublishError
from lading.commands.publish_staging_tree import resolve_staged_crate_root

from .conftest import (
    make_config,
    make_dependency_chain,
    make_failing_runner,
    make_workspace,
    prepare_staging_root,
)

if typ.TYPE_CHECKING:
    from pathlib import Path


@dc.dataclass(frozen=True, slots=True)
class _HintCase:
    """The invocation mode, raw cargo output, and Cargo home for one case."""

    live: bool
    stderr: str
    cargo_home: str


def _publish_failure_message(
    tmp_path: Path,
    case: _HintCase,
    *,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, Path]:
    """Return the publish failure message and the staged crate root it used."""
    monkeypatch.setenv("CARGO_HOME", case.cargo_home)
    workspace_root = tmp_path / "workspace"
    plan = publish.plan_publication(
        make_workspace(workspace_root, *make_dependency_chain(workspace_root)),
        make_config(),
    )
    staging_root = prepare_staging_root(plan, tmp_path)
    preparation = publish_staging.PublishPreparation(staging_root=staging_root)
    state = publish_pipeline._PublicationPipelineState(
        plan,
        preparation,
        publish_pipeline._PublishExecutionOptions(live=case.live, allow_dirty=True),
    )
    crate = plan.publishable[0]
    crate_root = resolve_staged_crate_root(crate, plan, staging_root)

    with pytest.raises(PublishError) as excinfo:
        publish_pipeline._publish_crate(
            crate,
            state,
            runner=make_failing_runner(stderr=case.stderr),
        )

    return str(excinfo.value), crate_root


def test_live_missing_token_failure_appends_a_cargo_home_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live missing-token failure names the effective CARGO_HOME."""
    cargo_home = tmp_path / "cargo-home"

    message, _crate_root = _publish_failure_message(
        tmp_path,
        _HintCase(
            live=True,
            stderr="error: no token found, please run `cargo login`",
            cargo_home=str(cargo_home),
        ),
        monkeypatch=monkeypatch,
    )

    expected_fragments = (
        "cargo publish failed for crate alpha",
        "no token found",
        f"CARGO_HOME {cargo_home}",
        "Follow the `cargo login` command in Cargo's message above",
        "absolute CARGO_HOME",
    )
    missing = [fragment for fragment in expected_fragments if fragment not in message]
    assert not missing, f"the hint must name {missing!r}; got:\n{message}"


def test_live_missing_token_hint_leaves_login_advice_to_cargo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hint must not suggest a login that may target another registry."""
    message, _crate_root = _publish_failure_message(
        tmp_path,
        _HintCase(
            live=True,
            stderr="error: no token found",
            cargo_home=str(tmp_path / "cargo-home"),
        ),
        monkeypatch=monkeypatch,
    )

    assert "Run `cargo login` to store" not in message, (
        "a generic cargo login would authenticate to the wrong registry"
    )


def test_live_missing_token_hint_resolves_a_relative_cargo_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative CARGO_HOME is resolved against the staged crate directory."""
    message, crate_root = _publish_failure_message(
        tmp_path,
        _HintCase(
            live=True,
            stderr="error: no token found",
            cargo_home="relative-cargo-home",
        ),
        monkeypatch=monkeypatch,
    )

    expected = crate_root / "relative-cargo-home"
    assert str(expected) in message, (
        "Cargo resolves a relative CARGO_HOME against its working directory"
    )
    assert "a relative CARGO_HOME resolved against the staged crate directory" in (
        message
    ), "the hint must flag the relative CARGO_HOME resolution"


def test_dry_run_missing_token_failure_has_no_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dry-run failure keeps the raw detail without the live-only hint."""
    message, _crate_root = _publish_failure_message(
        tmp_path,
        _HintCase(
            live=False,
            stderr="error: no token found",
            cargo_home=str(tmp_path / "cargo-home"),
        ),
        monkeypatch=monkeypatch,
    )

    assert "no token found" in message, "the raw cargo detail must be preserved"
    assert "Cargo reported that no registry token was found" not in message, (
        "the remediation hint belongs to live publication only"
    )


def test_live_unrelated_failure_has_no_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live failure without the missing-token diagnostic gains no hint."""
    message, _crate_root = _publish_failure_message(
        tmp_path,
        _HintCase(
            live=True,
            stderr="error: failed to verify token: network offline",
            cargo_home=str(tmp_path / "cargo-home"),
        ),
        monkeypatch=monkeypatch,
    )

    assert "network offline" in message, (
        "the unrelated failure detail must be preserved"
    )
    assert "Cargo reported that no registry token was found" not in message, (
        "an unrelated failure must not gain the hint"
    )
