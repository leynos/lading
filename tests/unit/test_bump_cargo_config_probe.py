"""Unit tests for the Cargo configuration probing helpers."""

from pathlib import Path

import pytest

from lading.commands.bump_cargo_config_probe import (
    MAX_CONFIG_BYTES,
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
