"""Unit tests for the bump Cargo session wiring helpers."""

import collections.abc as cabc
import typing as typ
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import bump_cargo_wiring, bump_lockfiles
from lading.commands.bump import BumpOptions
from lading.commands.bump_cargo_session import CargoSession
from lading.commands.bump_lockfile_planning import LockfilePlan
from tests.helpers.workspace_builders import _make_workspace


class _SubclassedRepository(bump_lockfiles.CargoLockfileRepository):
    """A caller subclass that overrides ``plan_lockfiles``."""

    def plan_lockfiles(
        self,
        workspace_root: Path,
        lockfile_manifests: cabc.Sequence[str],
    ) -> LockfilePlan:
        """Fail if the pipeline reaches this overridden method."""
        message = "the subclass override must be preserved, not rebound"
        raise AssertionError(message)


def _session_stub() -> CargoSession:
    """Return a minimal session carrying a sentinel runner and environment."""
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot

    trust = CargoTrustSnapshot(
        workspace_root=Path("/ws"),
        consent=True,
        sources=(),
        digests={},
        absent_optionals=(),
    )

    def runner(*_a: object, **_k: object) -> tuple[int, str, str]:
        """Return success for any invocation."""
        return 0, "", ""

    return CargoSession(
        workspace_root=Path("/ws"),
        cargo_home=Path("/h"),
        temporary_dir=Path("/t"),
        environ={"CARGO_HOME": "/h"},
        trust=trust,
        base_runner=runner,
    )


def _options(repository: object, *, rebuild: bool | None = None) -> BumpOptions:
    """Return options bound to ``repository``."""
    return BumpOptions(
        rebuild_lockfiles=rebuild,
        configuration=config_module.LadingConfig(),
        lockfile_repository=typ.cast("typ.Any", repository),
    )


def test_session_repository_rebinds_the_exact_builtin(tmp_path: Path) -> None:
    """The exact built-in adapter is rebound to the session's runner and env."""
    session = _session_stub()
    options = _options(bump_lockfiles.CargoLockfileRepository())

    result = bump_cargo_wiring.session_repository(options, session, session.trust)

    assert isinstance(result, bump_lockfiles.CargoLockfileRepository), (
        "the built-in adapter must be reused"
    )
    assert result.runner is not None, "the repository must be bound to a runner"
    assert result.environ == session.environ, "the environment must be the session's"
    assert result.trust is session.trust, "the trust decision must be forwarded"


def test_session_repository_keeps_a_subclass() -> None:
    """A caller subclass is returned unchanged, preserving its overrides."""
    session = _session_stub()
    subclass = _SubclassedRepository()
    options = _options(subclass)

    assert bump_cargo_wiring.session_repository(options, session, session.trust) is (
        subclass
    ), "a subclass override must survive"


def test_session_repository_keeps_a_foreign_repository() -> None:
    """An arbitrary caller repository is trusted and returned unchanged."""

    class _Foreign:
        """A repository double that is not the built-in adapter."""

    foreign = _Foreign()
    options = _options(foreign)

    assert bump_cargo_wiring.session_repository(options, None, None) is foreign, (
        "a caller-supplied repository is not rebound"
    )


def test_session_repository_returns_configured_without_a_session() -> None:
    """With no session, the configured repository is returned unchanged."""
    configured = bump_lockfiles.CargoLockfileRepository()
    options = _options(configured)

    assert bump_cargo_wiring.session_repository(options, None, None) is configured, (
        "no session must leave the repository unchanged"
    )


def test_base_runner_returns_the_builtin_runner_only() -> None:
    """The base runner is taken from the exact built-in adapter only."""

    def runner(*_a: object, **_k: object) -> tuple[int, str, str]:
        """Return success."""
        return 0, "", ""

    builtin = bump_lockfiles.CargoLockfileRepository(runner=runner)
    assert bump_cargo_wiring.base_runner(_options(builtin)) is runner, (
        "the built-in adapter's runner is returned"
    )
    assert bump_cargo_wiring.base_runner(_options(_SubclassedRepository())) is None, (
        "a subclass does not contribute a base runner"
    )


def test_compose_base_options_honours_the_explicit_rebuild_flag(tmp_path: Path) -> None:
    """An explicit rebuild flag overrides the configuration default."""
    configuration = config_module.LadingConfig(
        bump=config_module.BumpConfig(rebuild_lockfiles=False)
    )
    options = BumpOptions(rebuild_lockfiles=True, configuration=configuration)

    composed = bump_cargo_wiring.compose_base_options(
        options, configuration, _make_workspace(tmp_path), (None, None)
    )

    assert composed.rebuild_lockfiles is True, (
        "the explicit flag must win over the configuration default"
    )


def test_compose_base_options_falls_back_to_configuration(tmp_path: Path) -> None:
    """An absent rebuild flag resolves to the configuration default."""
    configuration = config_module.LadingConfig(
        bump=config_module.BumpConfig(rebuild_lockfiles=True)
    )
    options = BumpOptions(rebuild_lockfiles=None, configuration=configuration)

    composed = bump_cargo_wiring.compose_base_options(
        options, configuration, _make_workspace(tmp_path), (None, None)
    )

    assert composed.rebuild_lockfiles is True, (
        "an unset flag must resolve to the configuration default"
    )


def test_compose_base_options_forwards_dependency_settings(tmp_path: Path) -> None:
    """Dependency sections and workspace-section opt-in are carried through."""
    configuration = config_module.LadingConfig()
    options = BumpOptions(
        configuration=configuration,
        dependency_sections={"dependencies": ("alpha",)},
        include_workspace_sections=True,
    )

    composed = bump_cargo_wiring.compose_base_options(
        options, configuration, _make_workspace(tmp_path), (None, None)
    )

    assert composed.include_workspace_sections is True, (
        "the workspace-section opt-in must be forwarded"
    )
    assert composed.dependency_sections == {"dependencies": ("alpha",)}, (
        "the dependency sections must be forwarded"
    )


def test_environ_without_runner_is_rejected() -> None:
    """A repository that sets environ without a runner is refused."""
    with pytest.raises(ValueError, match="environ without a runner"):
        bump_lockfiles.CargoLockfileRepository(environ={"CARGO_HOME": "/h"})
