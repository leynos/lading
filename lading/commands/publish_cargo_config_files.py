"""Read candidate registry defaults from Cargo configuration files.

Find configuration along Cargo's directory search path and honour the
legacy file name when both names exist. Yield defaults lazily for the
digest registry guard to combine with the environment setting.
"""

import collections.abc as cabc
import stat
import tomllib
import typing as typ

from lading.commands.publish_errors import ExpectedDigestsError

if typ.TYPE_CHECKING:
    from pathlib import Path


# Cargo reads the extensionless name when both exist in one directory.
_CONFIG_NAMES = ("config", "config.toml")


def _config_in(location: Path) -> Path | None:
    """Return the one config file Cargo reads in ``location``, if any.

    Returns
    -------
    Path | None
        The preferred configuration file, or ``None`` if absent.

    Raises
    ------
    ExpectedDigestsError
        If a configured path cannot be inspected or is not a regular file.
    """
    for name in _CONFIG_NAMES:
        path = location / name
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            continue
        except OSError as exc:
            message = f"Cannot inspect Cargo configuration {path}: {exc}"
            raise ExpectedDigestsError(message) from exc
        if not stat.S_ISREG(mode):
            message = f"Cargo configuration {path} is not a regular file"
            raise ExpectedDigestsError(message)
        return path
    return None


def _candidate_files(start: Path, cargo_home: Path | None) -> cabc.Iterator[Path]:
    """Yield the files in Cargo's precedence order and stop with the caller."""
    locations = [directory / ".cargo" for directory in (start, *start.parents)]
    if cargo_home is not None:
        # Relative Cargo homes resolve against the directory Cargo runs in.
        locations.append(start / cargo_home)
    for location in locations:
        if path := _config_in(location):
            yield path


def member_config_files(staging_root: Path, crate_root: Path) -> cabc.Iterator[Path]:
    """Yield the configuration from ``crate_root`` up to, not at, the root.

    Yields
    ------
    Path
        The file Cargo reads in each directory that has one, nearest to the
        crate first.

    Raises
    ------
    ExpectedDigestsError
        If a configured path cannot be inspected or is not a regular file.
    """  # ruff: ignore[extraneous-docstring-exception] -- raised by _config_in
    for directory in (crate_root, *crate_root.parents):
        if directory == staging_root:
            return
        if path := _config_in(directory / ".cargo"):
            yield path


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
    """  # ruff: ignore[extraneous-docstring-exception] -- raised by _default_from
    for path in _candidate_files(start, cargo_home):
        yield _default_from(path)
