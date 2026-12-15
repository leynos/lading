"""Integration tests for the bump Cargo trust decision against real Cargo.

The default refusal and the trusted success are proved here with the installed
``cargo`` rather than a stub: a stubbed runner cannot show that a trusted
workspace configuration reaches a real ``cargo update`` or that the confined
default never launches Cargo at all. The vendor source is a hand-built
directory registry so the approved run resolves offline.
"""

import json
import shutil
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import bump
from lading.utils.confinement import BumpPreflightError

pytestmark = [
    pytest.mark.timeout(120),
    pytest.mark.skipif(
        shutil.which("cargo") is None, reason="cargo is unavailable on this host"
    ),
]

_CARGO_TOML = "Cargo.toml"
_PLANTED_CRATE = "planted-dep"


@pytest.fixture(autouse=True)
def _isolated_cargo(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Isolate Cargo state and refuse network access for every test."""
    monkeypatch.setenv("CARGO_HOME", str(tmp_path_factory.mktemp("cargo-home")))
    monkeypatch.setenv("CARGO_NET_OFFLINE", "true")
    monkeypatch.delenv("CARGO_RESOLVER_LOCKFILE_PATH", raising=False)


def _host_has_ancestor_config(root: Path) -> bool:
    """Return whether any ancestor above ``root`` holds Cargo configuration.

    The bump trust decision probes every ancestor of the workspace root. When
    the test's temporary base sits under a directory that already has a
    ``.cargo/config`` (a home directory with an sccache wrapper, for example),
    the trusted run would legitimately refuse it, so the trusted case skips
    rather than failing on host state the test does not control.

    Returns
    -------
    bool
        ``True`` when an ancestor of ``root`` carries Cargo configuration.
    """
    for ancestor in root.resolve().parents:
        cargo_dir = ancestor / ".cargo"
        if (cargo_dir / "config").is_file() or (cargo_dir / "config.toml").is_file():
            return True
    return False


def _write_root_workspace(root: Path) -> None:
    """Write a single-crate workspace that depends on the vendored crate."""
    (root / "src").mkdir(parents=True)
    (root / "src" / "lib.rs").write_text("", encoding="utf-8")
    (root / _CARGO_TOML).write_text(
        "[package]\n"
        'name = "release-crate"\n'
        'version = "0.1.0"\n'
        'edition = "2021"\n\n'
        "[dependencies]\n"
        f'{_PLANTED_CRATE} = "0.1.0"\n',
        encoding="utf-8",
    )


def _write_directory_source(root: Path) -> Path:
    """Write a hand-built directory registry and its replacement config."""
    crate = root / "vendor" / _PLANTED_CRATE
    (crate / "src").mkdir(parents=True)
    (crate / _CARGO_TOML).write_text(
        f'[package]\nname = "{_PLANTED_CRATE}"\nversion = "0.1.0"\nedition = "2021"\n',
        encoding="utf-8",
    )
    (crate / "src" / "lib.rs").write_text("", encoding="utf-8")
    # A directory source requires a checksum file; an empty checksum set is
    # accepted because nothing is being verified against a registry.
    (crate / ".cargo-checksum.json").write_text(
        json.dumps({"files": {}, "package": None}), encoding="utf-8"
    )
    config = root / ".cargo" / "config.toml"
    config.parent.mkdir()
    config.write_text(
        "[source.crates-io]\n"
        'replace-with = "vendored-sources"\n\n'
        "[source.vendored-sources]\n"
        'directory = "vendor"\n',
        encoding="utf-8",
    )
    return config


def _lockfile_version(root: Path) -> str:
    """Return the locked version of the planted crate."""
    import tomllib

    document = tomllib.loads((root / "Cargo.lock").read_text(encoding="utf-8"))
    return next(
        package["version"]
        for package in document["package"]
        if package["name"] == _PLANTED_CRATE
    )


def test_default_refuses_a_workspace_config_before_cargo(tmp_path: Path) -> None:
    """An untrusted workspace configuration refuses the bump and writes nothing."""
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    _write_root_workspace(root)
    _write_directory_source(root)
    inventory = sorted(path.relative_to(root) for path in root.rglob("*"))
    # Record file bytes too: an inventory alone would miss an in-place rewrite of
    # an existing manifest before the refusal.
    contents = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }

    with pytest.raises(BumpPreflightError) as excinfo:
        bump.run(root, "1.2.3")

    assert "--trust-workspace-cargo-config" in str(excinfo.value), (
        "the default refusal must name the consent flag"
    )
    assert not (root / "Cargo.lock").exists(), (
        "the refused run must not let Cargo create a lockfile"
    )
    after_inventory = sorted(path.relative_to(root) for path in root.rglob("*"))
    assert after_inventory == inventory, "the refused run must not add or remove files"
    after_contents = {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }
    assert after_contents == contents, (
        "the refused run must leave every file byte-for-byte unchanged"
    )


def test_trusted_release_resolves_through_approved_source_replacement(
    tmp_path: Path,
) -> None:
    """Consent loads the reviewed source replacement and a real update succeeds."""
    root = tmp_path.resolve() / "workspace"
    root.mkdir()
    _write_root_workspace(root)
    _write_directory_source(root)
    if _host_has_ancestor_config(root):
        pytest.skip("host ancestry carries Cargo configuration")

    message = bump.run(
        root,
        "1.2.3",
        options=bump.BumpOptions(
            configuration=config_module.LadingConfig(),
            trust_workspace_cargo_config=True,
        ),
    )

    assert "Cargo.lock (lockfile)" in message, (
        "the trusted run must report the regenerated lockfile"
    )
    assert (root / "Cargo.lock").exists(), "the trusted run must create the lockfile"
    assert _lockfile_version(root) == "0.1.0", (
        "the approved directory source must resolve the planted dependency"
    )
    assert 'version = "1.2.3"' in (root / _CARGO_TOML).read_text(encoding="utf-8"), (
        "the manifest must carry the bumped version"
    )
