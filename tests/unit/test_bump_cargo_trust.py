"""Unit tests for the bump Cargo trust decision and drift rechecks."""

import typing as typ
from pathlib import Path

import pytest

from lading.commands import bump_cargo_freshness
from lading.commands.bump_cargo_config_overlap import reject_config_write_overlap
from lading.commands.bump_cargo_config_sources import source_paths
from lading.commands.bump_cargo_trust import (
    CargoTrustSnapshot,
    establish_cargo_trust,
    require_fresh_trust,
)
from lading.utils.confinement import BumpPreflightError

if typ.TYPE_CHECKING:
    from lading.commands.bump_cargo_trust import SystemConfigProbe


def _no_system(_root: Path) -> tuple[Path, ...]:
    """Report no system configuration for a test that injected no file."""
    return ()


def _write(path: Path, text: str = "[alias]\na = 1\n") -> Path:
    """Write ``text`` to ``path``, creating parents, and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _root(tmp_path: Path) -> Path:
    """Return a canonical workspace root with a root manifest.

    The trust decision probes every real ancestor of the workspace root. When
    the test's temporary base sits under a directory that already has Cargo
    configuration (a home with an sccache wrapper, for example), the case would
    see an unplanned ancestor source, so it skips rather than failing on host
    state the test does not control.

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


def _trust(
    root: Path, *, consent: bool, system: SystemConfigProbe = _no_system
) -> CargoTrustSnapshot:
    """Establish trust with the system probe stubbed unless overridden."""
    return establish_cargo_trust(root, {}, trust_workspace=consent, system_probe=system)


def test_no_configuration_is_approved_without_consent(tmp_path: Path) -> None:
    """A workspace with no Cargo configuration is approved under confinement."""
    snapshot = _trust(_root(tmp_path), consent=False)

    assert not snapshot.sources, "there is nothing to approve"
    assert snapshot.consent is False, "the decision records the confined default"


def test_workspace_config_is_refused_without_consent(tmp_path: Path) -> None:
    """A workspace configuration refuses the run and names the flag."""
    root = _root(tmp_path)
    config = _write(root / ".cargo" / "config.toml")

    with pytest.raises(BumpPreflightError) as excinfo:
        _trust(root, consent=False)

    assert str(config) in str(excinfo.value), "the file must be named"
    assert "--trust-workspace-cargo-config" in str(excinfo.value), (
        "the refusal must name the consent flag"
    )


def test_workspace_config_is_approved_with_consent(tmp_path: Path) -> None:
    """Consent approves the workspace file and records its digest."""
    root = _root(tmp_path)
    config = _write(root / ".cargo" / "config.toml")

    snapshot = _trust(root, consent=True)

    assert source_paths(snapshot.sources) == (config,), "the workspace file is approved"
    assert config.resolve() in snapshot.digests, "its digest is recorded"


def test_an_in_workspace_include_is_approved_with_consent(tmp_path: Path) -> None:
    """A review-approved include inside the workspace is trusted too."""
    root = _root(tmp_path)
    _write(root / ".cargo" / "config.toml", 'include = ["extra.toml"]\n')
    extra = _write(root / ".cargo" / "extra.toml")

    snapshot = _trust(root, consent=True)

    assert extra in source_paths(snapshot.sources), (
        "the in-workspace include is approved"
    )


def test_an_ancestor_config_is_refused_even_with_consent(tmp_path: Path) -> None:
    """An ancestor Cargo configuration is refused however the caller opts in."""
    root = _root(tmp_path)
    ancestor = _write(tmp_path / ".cargo" / "config.toml")

    with pytest.raises(BumpPreflightError) as excinfo:
        _trust(root, consent=True)

    assert str(ancestor) in str(excinfo.value), (
        "the ancestor file must be named as outside the workspace"
    )


def test_an_ancestor_config_resolving_into_the_workspace_is_still_refused(
    tmp_path: Path,
) -> None:
    """An ancestor source is refused by provenance, whatever it resolves to."""
    root = _root(tmp_path)
    # The ancestor .cargo directory is a symlink into the workspace, so the
    # ancestor file's resolved path is inside the workspace; provenance must
    # still refuse it because workspace consent covers only the root layer.
    inside = _write(root / "planted.toml")
    (tmp_path / ".cargo").symlink_to(inside.parent, target_is_directory=True)
    (tmp_path / ".cargo" / "config.toml").write_text(
        "[alias]\nx = 1\n", encoding="utf-8"
    )

    with pytest.raises(BumpPreflightError):
        _trust(root, consent=True)


def test_an_include_escaping_the_workspace_is_refused(tmp_path: Path) -> None:
    """An include that leaves the workspace is refused."""
    root = _root(tmp_path)
    outside = _write(tmp_path / "outside.toml")
    _write(
        root / ".cargo" / "config.toml",
        f'include = ["{outside}"]\n',
    )

    with pytest.raises(BumpPreflightError) as excinfo:
        _trust(root, consent=True)

    assert str(outside) in str(excinfo.value), "the escaping include must be named"


def test_a_system_config_is_refused(tmp_path: Path) -> None:
    """A present system configuration refuses the run."""
    root = _root(tmp_path)
    system_file = Path("/etc/cargo/config.toml")

    def probe(_root: Path) -> tuple[Path, ...]:
        """Report a synthetic system configuration."""
        return (system_file,)

    with pytest.raises(BumpPreflightError) as excinfo:
        _trust(root, consent=False, system=probe)

    assert str(system_file) in str(excinfo.value), (
        "the system configuration must be named"
    )


def test_an_unprovable_system_location_refuses(tmp_path: Path) -> None:
    """A system probe that cannot rule the location out refuses the run."""
    root = _root(tmp_path)

    def probe(_root: Path) -> tuple[Path, ...]:
        """Fail as an unreadable system directory."""
        reason = "denied"
        raise OSError(reason)

    with pytest.raises(BumpPreflightError) as excinfo:
        _trust(root, consent=False, system=probe)

    assert "cannot rule out" in str(excinfo.value), (
        "an unprovable system location must be refused"
    )


def test_fresh_trust_accepts_an_unchanged_configuration(tmp_path: Path) -> None:
    """A recheck passes when nothing changed."""
    root = _root(tmp_path)
    _write(root / ".cargo" / "config.toml")
    snapshot = _trust(root, consent=True)

    require_fresh_trust(snapshot, system_probe=_no_system)


def test_fresh_trust_detects_an_edited_approved_file(tmp_path: Path) -> None:
    """A changed approved file refuses the next Cargo boundary."""
    root = _root(tmp_path)
    config = _write(root / ".cargo" / "config.toml")
    snapshot = _trust(root, consent=True)
    config.write_text("[alias]\na = 2\n", encoding="utf-8")

    with pytest.raises(BumpPreflightError) as excinfo:
        require_fresh_trust(snapshot, system_probe=_no_system)

    assert "changed during the bump" in str(excinfo.value), "the drift must be reported"


def test_fresh_trust_rejects_a_provenance_swap(tmp_path: Path) -> None:
    """An ancestor symlink resolving to the approved file is refused.

    The resolved path and digest coincide with the approved workspace file, but
    the source's provenance changed, so the recheck must refuse it.
    """
    root = _root(tmp_path)
    approved = _write(root / ".cargo" / "config.toml")
    snapshot = _trust(root, consent=True)
    # Replace the ancestor ``.cargo`` directory with a symlink to the approved
    # one so the ancestor layer now resolves to the same bytes.
    ancestor = tmp_path / ".cargo"
    ancestor.symlink_to(approved.parent, target_is_directory=True)

    with pytest.raises(BumpPreflightError):
        require_fresh_trust(snapshot, system_probe=_no_system)


def test_fresh_trust_rejects_a_symlink_swap_to_the_same_bytes(
    tmp_path: Path,
) -> None:
    """An approved file swapped for a symlink to identical bytes is refused.

    The current canonical path changes, so the recheck must reject it even
    though the digest is unchanged.
    """
    root = _root(tmp_path)
    config = _write(root / ".cargo" / "config.toml", "[alias]\na = 1\n")
    snapshot = _trust(root, consent=True)
    external = _write(tmp_path / "external.toml", "[alias]\na = 1\n")
    config.unlink()
    config.symlink_to(external)

    with pytest.raises(BumpPreflightError) as excinfo:
        require_fresh_trust(snapshot, system_probe=_no_system)

    assert "changed destination" in str(excinfo.value), (
        "a swapped canonical destination must be reported"
    )


def test_fresh_trust_detects_a_newly_active_optional_include(
    tmp_path: Path,
) -> None:
    """An optional include that appears after the decision refuses the run."""
    root = _root(tmp_path)
    _write(
        root / ".cargo" / "config.toml",
        'include = [{ path = "later.toml", optional = true }]\n',
    )
    snapshot = _trust(root, consent=True)
    _write(root / ".cargo" / "later.toml")

    with pytest.raises(BumpPreflightError) as excinfo:
        require_fresh_trust(snapshot, system_probe=_no_system)

    assert "became active during the bump" in str(excinfo.value), (
        "a newly active optional include must be reported"
    )


def test_fresh_trust_detects_a_newly_created_workspace_config(
    tmp_path: Path,
) -> None:
    """A configuration file created after a confined decision is caught."""
    root = _root(tmp_path)
    snapshot = _trust(root, consent=False)
    _write(root / ".cargo" / "config.toml")

    with pytest.raises(BumpPreflightError) as excinfo:
        require_fresh_trust(snapshot, system_probe=_no_system)

    assert "became active during the bump" in str(excinfo.value), (
        "a newly created configuration file must be reported"
    )
    assert "cargo update --workspace --manifest-path" in str(excinfo.value), (
        "the drift refusal must name the lockfile repair step"
    )


def test_fresh_trust_detects_a_new_ancestor_config(tmp_path: Path) -> None:
    """An ancestor configuration created after the decision is caught."""
    root = _root(tmp_path)
    snapshot = _trust(root, consent=True)
    _write(tmp_path / ".cargo" / "config.toml")

    with pytest.raises(BumpPreflightError) as excinfo:
        require_fresh_trust(snapshot, system_probe=_no_system)

    assert "became active during the bump" in str(excinfo.value), (
        "a new ancestor configuration must be reported"
    )


def test_fresh_trust_detects_a_new_system_configuration(tmp_path: Path) -> None:
    """A system configuration appearing after the decision refuses the run."""
    root = _root(tmp_path)
    snapshot = _trust(root, consent=False)

    def probe(_root: Path) -> tuple[Path, ...]:
        """Report a system configuration that appeared later."""
        return (Path("/etc/cargo/config.toml"),)

    with pytest.raises(BumpPreflightError):
        require_fresh_trust(snapshot, system_probe=probe)


def test_write_overlap_with_an_approved_file_is_rejected(tmp_path: Path) -> None:
    """A plan that writes an approved configuration file is refused."""
    root = _root(tmp_path)
    config = _write(root / ".cargo" / "config.toml")
    snapshot = _trust(root, consent=True)

    with pytest.raises(BumpPreflightError) as excinfo:
        reject_config_write_overlap(snapshot, (root / "Cargo.toml", config))

    assert str(config) in str(excinfo.value), "the configuration target must be named"


def test_write_overlap_with_an_absent_optional_include_is_rejected(
    tmp_path: Path,
) -> None:
    """A plan that would create a recorded absent optional include is refused."""
    root = _root(tmp_path)
    _write(
        root / ".cargo" / "config.toml",
        'include = [{ path = "later.toml", optional = true }]\n',
    )
    snapshot = _trust(root, consent=True)
    later = root / ".cargo" / "later.toml"

    with pytest.raises(BumpPreflightError):
        reject_config_write_overlap(snapshot, (later,))


def test_an_unrelated_write_target_is_allowed(tmp_path: Path) -> None:
    """An ordinary manifest target does not collide with the decision."""
    root = _root(tmp_path)
    snapshot = _trust(root, consent=False)

    reject_config_write_overlap(snapshot, (root / "Cargo.toml",))


def test_the_system_probe_reports_real_files(tmp_path: Path) -> None:
    """The production probe finds a regular ``cargo/config`` under its root."""
    system_root = tmp_path / "etc"
    _write(system_root / "cargo" / "config")

    found = bump_cargo_freshness.probe_system_config(system_root)

    assert found == (system_root / "cargo" / "config",), (
        "the legacy system config is reported"
    )


def test_the_system_probe_is_empty_without_files(tmp_path: Path) -> None:
    """An empty system directory contributes nothing."""
    assert not bump_cargo_freshness.probe_system_config(tmp_path / "etc"), (
        "a missing system directory is clear"
    )
