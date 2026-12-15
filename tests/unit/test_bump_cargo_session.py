"""Unit tests for the isolated Cargo session environment and runner wrapper."""

import collections.abc as cabc
import os
import typing as typ
from pathlib import Path

import pytest

from lading.commands.bump_cargo_session import (
    build_cargo_environment,
    filter_path,
    open_session,
)
from lading.commands.bump_cargo_temp import require_outside_workspace
from lading.commands.bump_cargo_trust import CargoTrustSnapshot, establish_cargo_trust
from lading.utils.confinement import BumpPreflightError

if typ.TYPE_CHECKING:
    from lading.runtime import CaptureControls


def _no_system(_root: Path) -> tuple[Path, ...]:
    """Report no system configuration."""
    return ()


def _root(tmp_path: Path) -> Path:
    """Return a canonical workspace root with a root manifest.

    The trust decision probes every real ancestor of the workspace root, so a
    host whose ancestry already holds Cargo configuration would perturb these
    cases; skip rather than fail on host state the test does not control.

    Returns
    -------
    Path
        The canonical workspace root.
    """
    root = (tmp_path / "workspace").resolve()
    for ancestor in root.parents:
        cargo_dir = ancestor / ".cargo"
        if (cargo_dir / "config").is_file() or (cargo_dir / "config.toml").is_file():
            pytest.skip("host ancestry carries Cargo configuration")
    root.mkdir(parents=True)
    (root / "Cargo.toml").write_text("[workspace]\n", encoding="utf-8")
    return root


def _trust(root: Path, *, consent: bool = False) -> CargoTrustSnapshot:
    """Return a trust decision for ``root`` with the system probe stubbed out."""
    return establish_cargo_trust(
        root, {}, trust_workspace=consent, system_probe=_no_system
    )


class _RecordingRunner:
    """Record calls and answer every command with success."""

    def __init__(self) -> None:
        """Start with an empty journal."""
        self.calls: list[
            tuple[tuple[str, ...], Path | None, cabc.Mapping[str, str] | None]
        ] = []

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the invocation and return success."""
        del controls
        self.calls.append((tuple(command), cwd, env))
        return 0, "", ""


def test_build_environment_drops_ambient_cargo_state(tmp_path: Path) -> None:
    """Toolchain, registry, wrapper and git variables never reach the child."""
    cargo_home = tmp_path / "private-home"
    temporary = tmp_path / "private-tmp"
    environment = build_cargo_environment(
        workspace_root=tmp_path / "ws",
        cargo_home=cargo_home,
        temporary_dir=temporary,
        base={
            "PATH": "/usr/bin",
            "HOME": "/operator",
            "CARGO_TOKEN": "secret",
            "CARGO_HOME": "/operator/.cargo",
            "RUSTC_WRAPPER": "/wrap",
            "RUSTUP_HOME": "/rustup",
            "RUSTUP_TOOLCHAIN": "nightly",
            "GIT_CONFIG_GLOBAL": "/evil",
            "CARGO_NET_OFFLINE": "true",
            "HTTPS_PROXY": "http://proxy:3128",
            "SSL_CERT_FILE": "/ca.pem",
        },
    )

    assert environment["CARGO_HOME"] == str(cargo_home), "the private home is forced"
    assert environment["TMPDIR"] == str(temporary), "the private temp dir is forced"
    assert environment["CARGO_NET_OFFLINE"] == "true", (
        "the restrictive offline switch is preserved"
    )
    for kept in ("RUSTUP_HOME", "RUSTUP_TOOLCHAIN", "HTTPS_PROXY", "SSL_CERT_FILE"):
        assert kept in environment, (
            f"{kept} must reach the child so it can find a toolchain and network"
        )
    for dropped in ("CARGO_TOKEN", "RUSTC_WRAPPER", "GIT_CONFIG_GLOBAL"):
        assert dropped not in environment, f"{dropped} must not reach the child"


def test_build_environment_filters_the_path(tmp_path: Path) -> None:
    """Empty, relative, and checkout PATH entries are removed."""
    checkout_entry = str(tmp_path / "ws" / "bin")
    base_path = os.pathsep.join(["/usr/bin", "", "relative", checkout_entry, "/bin"])
    environment = build_cargo_environment(
        workspace_root=tmp_path / "ws",
        cargo_home=tmp_path / "home",
        temporary_dir=tmp_path / "tmp",
        base={"PATH": base_path},
    )

    assert environment["PATH"].split(os.pathsep) == ["/usr/bin", "/bin"], (
        "only absolute, non-checkout entries survive"
    )


def test_filter_path_keeps_the_root_outside_entries(tmp_path: Path) -> None:
    """A PATH entry resolving inside the root is dropped."""
    inside = str(tmp_path / "ws" / "sub")
    base = os.pathsep.join(["/usr/bin", inside, "/bin"])

    assert filter_path(base, tmp_path / "ws") == os.pathsep.join([
        "/usr/bin",
        "/bin",
    ]), "the checkout entry is removed and the rest kept"


def test_open_session_creates_a_private_home_outside_the_checkout(
    tmp_path: Path,
) -> None:
    """The session owns a private Cargo home and temporary directory."""
    root = _root(tmp_path)

    with open_session(root, _trust(root), base_runner=_RecordingRunner(), base={}) as s:
        assert s.cargo_home.is_dir(), "the private Cargo home exists"
        assert s.temporary_dir.is_dir(), "the private temp dir exists"
        assert root not in s.cargo_home.parents, (
            "the Cargo home must be outside the checkout"
        )
        assert s.environ["CARGO_HOME"] == str(s.cargo_home), (
            "the environment points at the private home"
        )


def test_the_session_runner_confines_cargo_only(tmp_path: Path) -> None:
    """Cargo invocations receive the replacement environment; others do not."""
    root = _root(tmp_path)
    base = _RecordingRunner()

    with open_session(
        root, _trust(root), base_runner=base, base={"PATH": "/usr/bin"}
    ) as s:
        s.runner(("git", "ls-files"))
        s.runner(("cargo", "metadata", "--no-deps"))
        environ = s.environ

    git_call, cargo_call = base.calls
    _git_command, _git_cwd, git_env = git_call
    _cargo_command, cargo_cwd, cargo_env = cargo_call
    assert git_env is None, "a non-Cargo invocation keeps the caller's environment"
    assert cargo_env == environ, "a Cargo invocation gets the session environment"
    assert cargo_cwd == root, "Cargo runs from the canonical workspace root"


def test_metadata_and_update_observe_the_same_cargo_home(tmp_path: Path) -> None:
    """Discovery metadata and the update share one CARGO_HOME.

    A caller supplies an ambient home that differs from any private one; both
    Cargo subcommands must still receive the session's single home, so the plan
    validated against metadata describes the update that runs later.
    """
    root = _root(tmp_path)
    base = _RecordingRunner()

    with open_session(
        root,
        _trust(root),
        base_runner=base,
        base={"PATH": "/usr/bin", "CARGO_HOME": str(tmp_path / "ambient-home")},
    ) as s:
        s.runner(("cargo", "metadata", "--format-version", "1", "--no-deps"))
        s.runner(("cargo", "update", "--workspace", "--manifest-path", "Cargo.toml"))
        private_home = s.environ["CARGO_HOME"]

    metadata_env = base.calls[0][2]
    update_env = base.calls[1][2]
    assert metadata_env is not None, (
        "the metadata invocation must carry the session environment"
    )
    assert update_env is not None, (
        "the update invocation must carry the session environment"
    )
    assert metadata_env["CARGO_HOME"] == private_home, (
        "metadata must use the session CARGO_HOME"
    )
    assert update_env["CARGO_HOME"] == private_home, (
        "update must use the same session CARGO_HOME"
    )
    assert private_home != str(tmp_path / "ambient-home"), (
        "the ambient home must be replaced, not inherited"
    )


def test_the_session_runner_rechecks_trust_before_cargo(tmp_path: Path) -> None:
    """A Cargo invocation after configuration drift is refused before launch."""
    root = _root(tmp_path)
    config = root / ".cargo" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[alias]\na = 1\n", encoding="utf-8")
    base = _RecordingRunner()

    with open_session(
        root, _trust(root, consent=True), base_runner=base, base={}
    ) as session:
        config.write_text("[alias]\na = 2\n", encoding="utf-8")
        with pytest.raises(BumpPreflightError):
            session.runner(("cargo", "update", "--workspace"))

    assert not base.calls, "no Cargo process may start after the drift"


def test_a_temporary_directory_inside_the_workspace_is_refused(
    tmp_path: Path,
) -> None:
    """A session temp dir inside the checkout is rejected."""
    root = _root(tmp_path)
    inside = root / "scratch"
    inside.mkdir()

    with pytest.raises(BumpPreflightError) as excinfo:
        require_outside_workspace(inside, root)

    assert "must lie outside the workspace" in str(excinfo.value), (
        "a temp dir inside the checkout must be refused"
    )
