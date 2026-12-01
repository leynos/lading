"""Tests for finding the registry Cargo's configuration makes the default."""

import typing as typ
from pathlib import Path

import pytest

from lading.commands import publish
from lading.commands.publish_cargo_config_files import configured_registry_defaults
from lading.commands.publish_digest_config import (
    CargoEnvironment,
    RegistryDefault,
    effective_default_registry,
    refuse_alternate_default_at,
)
from lading.commands.publish_digest_registry import registry_defaults_at
from lading.commands.publish_errors import ExpectedDigestsError

if typ.TYPE_CHECKING:
    from tests.helpers.publish_digests import PublishRig


def _read_default(
    start: Path, *, cargo_home: Path | None, env_default: str | None
) -> str | None:
    """Run the adapter and selection policy with a filesystem fixture."""
    return effective_default_registry(
        env_default, configured_registry_defaults(start, cargo_home)
    )


def _write_config(directory: Path, text: str, *, name: str = "config.toml") -> Path:
    """Write ``text`` to ``directory/.cargo/<name>`` and return the file."""
    target = directory / ".cargo" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def _default(registry: str) -> str:
    """Return a Cargo configuration whose default registry is ``registry``."""
    return f'[registry]\ndefault = "{registry}"\n'


def test_nothing_configured_means_no_default(tmp_path: Path) -> None:
    """An empty tree and no Cargo home leave Cargo on crates.io."""
    assert _read_default(tmp_path, cargo_home=None, env_default=None) is None, (
        "no configuration must give no default"
    )


def test_nearest_configuration_wins(tmp_path: Path) -> None:
    """The workspace's own config beats an ancestor's, which beats Cargo home."""
    root = tmp_path / "outer" / "ws"
    root.mkdir(parents=True)
    _write_config(tmp_path, _default("ancestor"))
    home = tmp_path / "home"
    (home).mkdir()
    (home / "config.toml").write_text(_default("home"), encoding="utf-8")

    assert _read_default(root, cargo_home=home, env_default=None) == ("ancestor"), (
        "an ancestor must beat Cargo home"
    )
    _write_config(root, _default("workspace"))
    assert _read_default(root, cargo_home=home, env_default=None) == ("workspace"), (
        "the workspace root must beat its ancestors"
    )


def test_environment_beats_every_file(tmp_path: Path) -> None:
    """``CARGO_REGISTRY_DEFAULT`` takes precedence over configuration."""
    _write_config(tmp_path, _default("configured"))

    assert (
        _read_default(tmp_path, cargo_home=None, env_default="from-env") == "from-env"
    ), "the environment must win"


def test_legacy_config_name_is_read(tmp_path: Path) -> None:
    """The legacy ``.cargo/config`` is honoured as Cargo does."""
    _write_config(tmp_path, _default("legacy"), name="config")

    assert _read_default(tmp_path, cargo_home=None, env_default=None) == ("legacy"), (
        "the legacy file name must be read"
    )


def test_file_without_a_default_defers_to_the_next(tmp_path: Path) -> None:
    """A config that sets other things does not mask a farther default."""
    root = tmp_path / "ws"
    root.mkdir()
    _write_config(root, "[build]\njobs = 2\n")
    _write_config(tmp_path, _default("ancestor"))

    assert _read_default(root, cargo_home=None, env_default=None) == ("ancestor"), (
        "only a file that sets registry.default decides"
    )


def test_malformed_configuration_is_reported(tmp_path: Path) -> None:
    """A config Cargo could not read is an error, not a guess."""
    _write_config(tmp_path, "[registry\n")

    with pytest.raises(ExpectedDigestsError, match="Cannot read Cargo configuration"):
        _read_default(tmp_path, cargo_home=None, env_default=None)


@pytest.mark.parametrize("where", ["workspace", "ancestor", "cargo_home"])
def test_configured_alternate_default_is_refused_before_anything_runs(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    where: str,
) -> None:
    """A Cargo-configured alternate default stops the run before staging."""
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir()
    match where:
        case "workspace":
            _write_config(digest_rig.root, _default("internal"))
        case "ancestor":
            _write_config(digest_rig.root.parent, _default("internal"))
        case _:
            (cargo_home / "config.toml").write_text(
                _default("internal"), encoding="utf-8"
            )

    with pytest.raises(ExpectedDigestsError, match=r"crates\.io only.*'internal'"):
        digest_rig.run(
            monkeypatch,
            live=True,
            expect_digests=digest_rig.digests_file(),
            environment=CargoEnvironment(None, cargo_home),
        )

    assert not digest_rig.cargo.calls, "nothing may be packaged or published"
    assert not digest_rig.build_directory.exists(), "nothing may be staged"


def test_configured_crates_io_default_proceeds(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Naming crates.io as the configured default is not another registry."""
    _write_config(digest_rig.root, _default("crates-io"))

    digest_rig.run(
        monkeypatch,
        live=True,
        expect_digests=digest_rig.digests_file(),
        environment=CargoEnvironment(None, tmp_path / "absent-cargo-home"),
    )

    assert digest_rig.cargo.crates_run("publish") == ["alpha", "beta", "gamma"], (
        "the run must proceed"
    )


def test_member_level_alternate_default_is_refused(
    digest_rig: PublishRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A member crate's own configuration can set a default, so it is checked."""
    _write_config(digest_rig.root / "beta", _default("internal"))

    with pytest.raises(ExpectedDigestsError, match=r"crate beta.*'internal'"):
        digest_rig.run(monkeypatch, live=True, expect_digests=digest_rig.digests_file())

    assert not digest_rig.cargo.calls, "nothing may be packaged or published"
    assert not digest_rig.build_directory.exists(), "nothing may be staged"


def test_extensionless_config_wins_when_both_files_exist(tmp_path: Path) -> None:
    """Cargo reads only ``config`` when ``config.toml`` sits beside it."""
    _write_config(tmp_path, _default("internal"), name="config")
    _write_config(tmp_path, _default("crates-io"), name="config.toml")

    assert _read_default(tmp_path, cargo_home=None, env_default=None) == ("internal"), (
        "the extensionless file must be the one that is read"
    )


def test_toml_config_is_ignored_when_the_extensionless_file_exists(
    tmp_path: Path,
) -> None:
    """An alternate default in the shadowed ``config.toml`` does not apply."""
    _write_config(tmp_path, "[build]\njobs = 1\n", name="config")
    _write_config(tmp_path, _default("internal"), name="config.toml")

    assert _read_default(tmp_path, cargo_home=None, env_default=None) is None, (
        "Cargo would not read the shadowed file, so neither does lading"
    )


def test_digests_without_a_resolved_cargo_environment_are_refused(
    digest_rig: PublishRig,
) -> None:
    """A programmatic caller must say what Cargo's environment is."""
    options = publish.PublishOptions(
        build_directory=digest_rig.build_directory,
        command_runner=digest_rig.cargo,
        expect_digests=digest_rig.digests_file(),
    )

    with pytest.raises(ExpectedDigestsError, match="cargo_environment"):
        publish.run(digest_rig.root, None, digest_rig.workspace(), options=options)

    assert not digest_rig.cargo.calls, "nothing may run on a guess"
    assert not digest_rig.build_directory.exists(), "nothing may be staged"


def test_alternate_default_only_above_the_staging_root_is_refused_after_staging(
    digest_rig: PublishRig,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """Cargo runs from the staged paths, so configuration above them counts."""
    staging_parent = tmp_path_factory.mktemp("staging-parent")
    _write_config(staging_parent, _default("internal"))
    monkeypatch.setenv("CARGO_REGISTRIES_INTERNAL_TOKEN", "fixture-registry-credential")

    with pytest.raises(ExpectedDigestsError, match=r"staged.*'internal'"):
        digest_rig.run(
            monkeypatch,
            live=True,
            expect_digests=digest_rig.digests_file(),
            build_directory=staging_parent / "build",
        )

    assert not digest_rig.cargo.calls, "nothing may be packaged or published"


def test_relative_cargo_home_is_resolved_against_each_invocation_directory(
    tmp_path: Path,
) -> None:
    """The original and staged paths each read their own relative Cargo home."""
    original = tmp_path / "checkout" / "ws"
    staged = tmp_path / "staging" / "ws"
    for directory in (original, staged):
        (directory / "chome").mkdir(parents=True)
    (staged / "chome" / "config.toml").write_text(
        _default("internal"), encoding="utf-8"
    )
    relative_home = Path("chome")

    assert (
        _read_default(original, cargo_home=relative_home, env_default=None) is None
    ), "the checkout's Cargo home has no alternate default"
    assert (
        _read_default(staged, cargo_home=relative_home, env_default=None) == "internal"
    ), "the staged invocation directory's Cargo home must be read"
    with pytest.raises(ExpectedDigestsError, match="staged crate"):
        refuse_alternate_default_at(
            registry_defaults_at(
                [("staged crate alpha", staged)], CargoEnvironment(None, relative_home)
            )
        )


def test_an_absolute_cargo_home_is_read_wherever_the_invocation_is(
    tmp_path: Path,
) -> None:
    """An absolute Cargo home does not move with the invocation directory."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text(_default("internal"), encoding="utf-8")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    assert _read_default(elsewhere, cargo_home=home, env_default=None) == "internal", (
        "the absolute home must apply from any directory"
    )


@pytest.mark.parametrize(
    ("environment", "configured", "expected"),
    [
        ("environment", ("member", "home"), "environment"),
        (None, (None, "member", "home"), "member"),
        ("", ("", "home"), "home"),
        (None, (None, ""), None),
    ],
)
def test_select_default_registry_uses_supplied_precedence(
    environment: str | None, configured: tuple[str | None, ...], expected: str | None
) -> None:
    """Select a default from resolved values without a filesystem."""
    assert effective_default_registry(environment, configured) == expected, (
        "environment wins first, then the nearest non-empty configured default"
    )


def test_registry_refusal_uses_only_resolved_input_values() -> None:
    """The policy chooses the first unsupported registry without reading files."""
    defaults = (
        RegistryDefault("workspace", "crates-io"),
        RegistryDefault("member", "private"),
    )
    with pytest.raises(ExpectedDigestsError, match="registry for member is 'private'"):
        refuse_alternate_default_at(defaults)


def test_configuration_permission_failure_is_preserved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed inspection is different from an absent configuration."""
    check = tmp_path / ".cargo" / "config"
    original = Path.stat
    denial = PermissionError("synthetic operating-system denial")

    def stat(path: Path, *, follow_symlinks: bool = True) -> object:
        """Report a controlled inspection result for this candidate only."""
        if path == check:
            raise denial
        return original(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", stat)
    with pytest.raises(
        ExpectedDigestsError, match="Cannot inspect Cargo configuration"
    ) as failed:
        _read_default(tmp_path, cargo_home=None, env_default=None)

    assert failed.value.__cause__ is denial, "the adapter should preserve the cause"
