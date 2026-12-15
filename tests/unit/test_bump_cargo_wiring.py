"""Unit tests for the bump Cargo session wiring helpers."""

import collections.abc as cabc
import dataclasses as dc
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


class _Foreign:
    """A repository double that is not the built-in adapter."""


@pytest.mark.parametrize(
    ("label", "repository", "with_session"),
    [
        ("subclass", _SubclassedRepository(), True),
        ("foreign", _Foreign(), True),
        ("configured-without-session", bump_lockfiles.CargoLockfileRepository(), False),
    ],
    ids=["subclass", "foreign", "configured-without-session"],
)
def test_session_repository_leaves_unrebindable_repositories_unchanged(
    label: str,
    repository: object,
    *,
    with_session: bool,
) -> None:
    """Only the exact built-in adapter under a session is rebound.

    A caller subclass keeps its overrides, a foreign repository is trusted
    programmatic code, and no session means nothing to bind to. Each must come
    back as the very object supplied, so identity is the assertion.
    """
    session = _session_stub() if with_session else None
    trust = session.trust if session is not None else None

    result = bump_cargo_wiring.session_repository(_options(repository), session, trust)

    assert result is repository, f"{label} must be returned unchanged"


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


@dc.dataclass(frozen=True, slots=True)
class _RebuildCase:
    """One row of the rebuild-flag resolution table.

    The row is a record rather than a parameter tuple so each field is named
    at the table and a generated case reads as one case, not four unrelated
    positional values.
    """

    flag: bool | None
    configured: bool
    expected: bool
    reason: str


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _RebuildCase(
                flag=True,
                configured=False,
                expected=True,
                reason="the explicit flag must win",
            ),
            id="flag-wins",
        ),
        pytest.param(
            _RebuildCase(
                flag=None,
                configured=True,
                expected=True,
                reason="an unset flag takes the default",
            ),
            id="flag-unset-default-true",
        ),
        pytest.param(
            _RebuildCase(
                flag=False,
                configured=True,
                expected=False,
                reason="an explicit false must win",
            ),
            id="flag-false-wins",
        ),
        pytest.param(
            _RebuildCase(
                flag=None,
                configured=False,
                expected=False,
                reason="an unset flag inherits false",
            ),
            id="both-false",
        ),
    ],
)
def test_compose_base_options_resolves_the_rebuild_flag(
    tmp_path: Path, case: _RebuildCase
) -> None:
    """The explicit flag wins; an unset flag falls back to the configuration.

    The table pins both halves of the resolution rule in one place, so a change
    that makes the flag or the default authoritative in every case fails a
    named row rather than passing one of two near-identical tests.
    """
    configuration = config_module.LadingConfig(
        bump=config_module.BumpConfig(rebuild_lockfiles=case.configured)
    )
    options = BumpOptions(rebuild_lockfiles=case.flag, configuration=configuration)

    composed = bump_cargo_wiring.compose_base_options(
        options, configuration, _make_workspace(tmp_path), (None, None)
    )

    assert composed.rebuild_lockfiles is case.expected, case.reason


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
