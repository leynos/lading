"""Read Cargo's candidate registry defaults from files in precedence order."""

import collections.abc as cabc
import tomllib
import typing as typ

from lading.commands.publish_errors import ExpectedDigestsError

if typ.TYPE_CHECKING:
    from pathlib import Path


# Cargo reads the extensionless name when both exist in one directory.
_CONFIG_NAMES = ("config", "config.toml")


def _config_in(location: Path) -> Path | None:
    """Return the one config file Cargo reads in ``location``, if any."""
    return next(
        (location / name for name in _CONFIG_NAMES if (location / name).is_file()),
        None,
    )


def _candidate_files(start: Path, cargo_home: Path | None) -> list[Path]:
    """Return Cargo's config files for a run in ``start``, highest precedence first."""
    locations = [directory / ".cargo" for directory in (start, *start.parents)]
    if cargo_home is not None:
        # Cargo resolves a relative CARGO_HOME against the directory it runs in
        # (so each start differs); an absolute one is unaffected by the join.
        locations.append(start / cargo_home)
    return [file for location in locations if (file := _config_in(location))]


def _default_from(config_file: Path) -> str | None:
    """Return the ``[registry] default`` ``config_file`` sets, if any."""
    try:
        document = tomllib.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        message = f"Cannot read Cargo configuration {config_file}: {exc}"
        raise ExpectedDigestsError(message) from exc
    registry = document.get("registry")
    default = registry.get("default") if isinstance(registry, cabc.Mapping) else None
    return default if isinstance(default, str) else None


def configured_registry_defaults(
    start: Path, cargo_home: Path | None
) -> cabc.Iterator[str | None]:
    """Read each configured default only when the caller needs to inspect it.

    Yields
    ------
    str | None
        The registry default from each existing file, highest precedence first.

    Raises
    ------
    ExpectedDigestsError
        If a configuration file inspected cannot be read or parsed.
    """  # ruff: ignore[docstring-extraneous-exception] -- raised by _default_from
    for path in _candidate_files(start, cargo_home):
        yield _default_from(path)
