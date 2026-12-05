"""Persist checked metrics only after the final credential set is known."""

import collections.abc as cabc
import sys
import typing as typ

import pytest

from lading.commands.publish_metrics import (
    CARGO_DURATION_METRIC,
    INDEX_LOOKUP_DOWNGRADE_METRIC,
)
from lading.runtime import CaptureControls
from lading.runtime.redacting_runner import redacting_runner
from lading.utils import metrics
from lading.utils.redaction import REDACTED
from lading.utils.secret_scope import SecretScope

from .index_missing_outputs import INDEX_MISSING_STDERR_BETA

if typ.TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers.publish_digests import PublishRig


@pytest.fixture(autouse=True)
def _isolated_metrics() -> cabc.Iterator[None]:
    """Keep this run's observations separate from other tests."""
    metrics.reset()
    yield
    metrics.reset()


def test_later_cargo_home_protects_earlier_publish_metrics(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A late synthetic value can match labels created for earlier crates."""
    first_home = tmp_path / "first-cargo-home"
    later_home = tmp_path / "later-cargo-home"
    first_home.mkdir()
    later_home.mkdir()
    (later_home / "credentials.toml").write_text(
        '[registry]\ntoken = "alpha"\n', encoding="utf-8"
    )
    scope = SecretScope()
    learn_from_home = redacting_runner(scope, cargo_home=first_home)
    digest_rig.cargo.failing["package", "beta"] = (101, INDEX_MISSING_STDERR_BETA)

    def cargo(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Simulate Cargo and discover a credential at a later command boundary."""
        if cwd is not None and tuple(command[:2]) == ("cargo", "package"):
            homes = {"alpha": first_home, "gamma": later_home}
            if (home := homes.get(cwd.name)) is not None:
                assert scope.redact("alpha") == "alpha", (
                    "the later value is still unknown"
                )
                status, _, _ = learn_from_home(
                    [sys.executable, "-c", "pass"],
                    cwd=cwd,
                    env={"CARGO_HOME": str(home)},
                    controls=CaptureControls(echo_stdout=False),
                )
                assert status == 0, "the command with its own Cargo home must run"
        return digest_rig.cargo(command, cwd=cwd, env=env, controls=controls)

    summary = digest_rig.run(
        monkeypatch,
        command_runner=cargo,
        scope=scope,
        expect_digests=digest_rig.digests_file(),
        allow_unpublished_workspace_deps=True,
    )

    assert scope.redact("alpha") == REDACTED, "the later command discovered the value"
    assert "alpha" not in summary, "mask the command's rendered summary as well"
    assert (
        metrics.duration_stats(
            CARGO_DURATION_METRIC, subcommand="package", crate=REDACTED
        ).count
        == 1
    ), "retain the earlier packaged-crate duration"
    assert (
        metrics.duration_stats(
            CARGO_DURATION_METRIC, subcommand="package", crate="alpha"
        ).count
        == 0
    ), "the global registry must not retain the original crate label"
    assert (
        metrics.counter_value(
            INDEX_LOOKUP_DOWNGRADE_METRIC, subcommand="package", missing_crate=REDACTED
        )
        == 1
    ), "retain the earlier downgrade count with a safe label"
    assert (
        metrics.counter_value(
            INDEX_LOOKUP_DOWNGRADE_METRIC, subcommand="package", missing_crate="alpha"
        )
        == 0
    ), "the global registry must not retain the original dependency label"
