"""Unit tests for the Cargo configuration probing helpers."""

import stat
from pathlib import Path

import pytest

from lading.commands.bump_cargo_config_probe import (
    MAX_CONFIG_BYTES,
    examine_or_none,
    load_source,
)
from lading.utils.confinement import BumpPreflightError


def _write(path: Path, text: str) -> Path:
    """Write ``text`` to ``path``, creating parents, and return it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_load_source_returns_document_and_digest(tmp_path: Path) -> None:
    """A configuration file is parsed and digested from one read."""
    config = _write(tmp_path / "config.toml", "[alias]\na = 1\n")

    document, digest = load_source(config)

    assert document["alias"]["a"] == 1, "the parsed document reflects the file"
    assert len(digest) == 64, "the digest is a SHA-256 hex string"


def test_load_source_rejects_an_oversized_file(tmp_path: Path) -> None:
    """A file beyond the size bound is refused before parsing."""
    big = tmp_path / "config"
    big.write_bytes(b"a" * (MAX_CONFIG_BYTES + 1))

    with pytest.raises(BumpPreflightError) as excinfo:
        load_source(big)

    assert "larger than" in str(excinfo.value), (
        "an oversized configuration must name the size bound"
    )


def test_examine_or_none_follows_a_symlink(tmp_path: Path) -> None:
    """Following links reports the target's status."""
    target = _write(tmp_path / "real.toml", "")
    link = tmp_path / "link.toml"
    link.symlink_to(target)

    status = examine_or_none(link)

    assert status is not None, "the followed target must exist"
    assert status.st_size == 0, "the followed status describes the regular target"


def test_examine_or_none_reports_a_symlink_when_not_following(tmp_path: Path) -> None:
    """Not following links reports the symlink itself."""
    target = _write(tmp_path / "real.toml", "")
    link = tmp_path / "link.toml"
    link.symlink_to(target)

    status = examine_or_none(link, follow_links=False)

    assert status is not None, "the symlink must exist"
    assert stat.S_ISLNK(status.st_mode), (
        "the non-following status describes the symlink"
    )


def test_examine_or_none_returns_none_for_absence(tmp_path: Path) -> None:
    """A missing path returns None."""
    assert examine_or_none(tmp_path / "absent") is None, "a missing file has no status"


def test_refuse_system_config_rejects_a_reported_file() -> None:
    """A non-empty system probe refuses the run."""
    from lading.commands.bump_cargo_freshness import refuse_system_config

    with pytest.raises(BumpPreflightError):
        refuse_system_config(lambda _root: (Path("/etc/cargo/config.toml"),))


def test_refuse_system_config_accepts_a_clear_location() -> None:
    """An empty system probe passes."""
    from lading.commands.bump_cargo_freshness import refuse_system_config

    refuse_system_config(lambda _root: ())


def test_load_source_accepts_exactly_the_size_bound(tmp_path: Path) -> None:
    """A file of exactly MAX_CONFIG_BYTES is read; one byte more is refused."""
    exact = tmp_path / "exact"
    exact.write_bytes(b"a" * MAX_CONFIG_BYTES)
    over = tmp_path / "over"
    over.write_bytes(b"a" * (MAX_CONFIG_BYTES + 1))

    # The exact-bound file parses as TOML only if it is valid; 'aaaa...' is not
    # valid TOML, so it raises the parse error, not the size error.
    with pytest.raises(BumpPreflightError) as exact_exc:
        load_source(exact)
    assert "larger than" not in str(exact_exc.value), (
        "an exactly-sized file must not trip the size bound"
    )
    with pytest.raises(BumpPreflightError) as over_exc:
        load_source(over)
    assert "larger than" in str(over_exc.value), (
        "one byte past the bound must be refused"
    )
