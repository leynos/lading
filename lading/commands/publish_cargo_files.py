"""Discover the Cargo configuration and credential files a publish reads.

This module owns discovery and readability classification. It searches the
``.cargo`` directories Cargo would read for one publishable crate, in Cargo's
precedence order, and reads the credentials file from the effective Cargo home.
Parsing lives in :mod:`lading.commands.publish_cargo_parse`, and the value
objects in :mod:`lading.commands.publish_cargo_model`.

Cargo's documented file rules are reproduced exactly:

- Configuration is discovered upwards from the directory Cargo runs in, and a
  deeper directory takes precedence; the Cargo home is the lowest priority.
- When both spellings exist, the extensionless ``config`` or ``credentials``
  is read and the ``.toml`` file is ignored.
- A path whose status cannot be read is classified as unreadable rather than
  absent.

Examples
--------
```python
from pathlib import Path

from lading.commands.publish_cargo_files import read_configuration_layers

layers = read_configuration_layers(Path("."), Path.home() / ".cargo")
[r.path for r in layers]
```
"""

import collections.abc as cabc
import dataclasses as dc
import stat
from pathlib import Path, PurePosixPath

from lading.commands.publish_cargo_model import (
    CargoConfigLayer,
    CredentialFile,
    FileReadStatus,
    ProviderSpec,
)
from lading.commands.publish_cargo_parse import (
    build_credential_file,
    parse_config_file,
    read_document,
)
from lading.stage_exclude_policy import (
    match_stage_exclude,
    workspace_relative_prefixes,
)

_CONFIG_FILENAMES = ("config", "config.toml")
_CREDENTIALS_FILENAMES = ("credentials", "credentials.toml")


@dc.dataclass(frozen=True, slots=True)
class ConfigurationSearch:
    """The staged context configuration discovery accounts for.

    Attributes
    ----------
    crate_root : Path | None
        The publishable crate's directory, standing in for the staged crate
        directory Cargo runs in.
    staging_parent : Path | None
        The directory the staged workspace is created under. Its configuration
        has lower precedence than the staged workspace's own files.
    stage_exclude : tuple[str, ...]
        Normalized ``publish.stage_exclude`` patterns. Configuration files
        staging omits are ignored, because Cargo will not see them either.
    """

    crate_root: Path | None = None
    staging_parent: Path | None = None
    stage_exclude: tuple[str, ...] = ()


def read_configuration_layers(
    workspace_root: Path,
    cargo_home: Path,
    *,
    options: ConfigurationSearch | None = None,
) -> tuple[CargoConfigLayer, ...]:
    """Return the configuration files one publish would read, by precedence.

    Cargo runs ``cargo publish`` from the staged crate directory and searches
    upwards. The staged tree mirrors the workspace, so ``crate_root`` stands in
    for that directory and ``staging_parent`` for the build directory Cargo
    reaches above the staged workspace root.

    Parameters
    ----------
    workspace_root : Path
        Root directory of the workspace being published.
    cargo_home : Path
        Effective Cargo home directory.
    options : ConfigurationSearch | None, optional
        The staged context. :data:`None` checks only the workspace root, as for
        a caller that supplied no graph.

    Returns
    -------
    tuple[CargoConfigLayer, ...]
        One parsed layer per discovered file, in increasing precedence order.
        The Cargo home comes first and the crate directory last.
    """
    active_options = ConfigurationSearch() if options is None else options
    return tuple(
        parse_config_file(path)
        for path in _config_candidates(workspace_root, cargo_home, active_options)
    )


def discover_credential_file(cargo_home: Path) -> CredentialFile:
    """Return the token-presence view of the Cargo credentials file.

    Parameters
    ----------
    cargo_home : Path
        Effective Cargo home directory.

    Returns
    -------
    CredentialFile
        The credentials file Cargo would read, classified.
    """
    path = _select_file(cargo_home, _CREDENTIALS_FILENAMES)
    if path is None:
        path = cargo_home / "credentials.toml"
    status, document = read_document(path)
    if document is None:
        return CredentialFile(path=path, status=status)
    return build_credential_file(path, status, document)


def _config_candidates(
    workspace_root: Path,
    cargo_home: Path,
    options: ConfigurationSearch,
) -> tuple[Path, ...]:
    """Return configuration files in increasing precedence order.

    Returns
    -------
    tuple[Path, ...]
        Existing configuration files, lowest precedence first.
    """
    directories: list[Path] = []
    if options.staging_parent is not None:
        directories.extend(_ancestor_config_dirs(options.staging_parent))
    directories.extend(
        _workspace_config_dirs(
            workspace_root,
            options.crate_root,
            staged=options.staging_parent is not None,
        )
    )
    candidates: list[Path] = []
    home_config = _select_file(cargo_home, _CONFIG_FILENAMES)
    if home_config is not None:
        candidates.append(home_config)
    candidates.extend(
        selected
        for directory in directories
        if (
            selected := _select_file(
                directory,
                _CONFIG_FILENAMES,
                workspace_root=workspace_root,
                stage_exclude=options.stage_exclude,
            )
        )
        is not None
    )
    return _deduplicate_last(candidates)


def _is_staged_out(
    workspace_root: Path, candidate: Path, patterns: cabc.Sequence[str]
) -> bool:
    """Return whether staging omits ``candidate`` from the workspace copy."""
    if not patterns:
        return False
    try:
        relative = candidate.relative_to(workspace_root)
    except ValueError:
        return False
    return any(
        match_stage_exclude(prefix, patterns) is not None
        for prefix in workspace_relative_prefixes(PurePosixPath(relative.as_posix()))
    )


def _ancestor_config_dirs(root: Path) -> tuple[Path, ...]:
    """Return ``root``'s ``.cargo`` directories from outermost to ``root``.

    Returns
    -------
    tuple[Path, ...]
        Candidate ``.cargo`` directories in increasing precedence order.
    """
    return (
        *(ancestor / ".cargo" for ancestor in reversed(root.parents)),
        root / ".cargo",
    )


def _workspace_config_dirs(
    workspace_root: Path, crate_root: Path | None, *, staged: bool
) -> tuple[Path, ...]:
    """Return the workspace-side ``.cargo`` directories for one crate.

    When the workspace is staged, the staging parent's ancestors replace the
    workspace root's ancestors in Cargo's search, so only the paths inside the
    workspace copy are returned here.

    Returns
    -------
    tuple[Path, ...]
        Candidate ``.cargo`` directories in increasing precedence order.
    """
    directories = (
        [workspace_root / ".cargo"]
        if staged
        else list(_ancestor_config_dirs(workspace_root))
    )
    if crate_root is None:
        return tuple(directories)
    try:
        relative = crate_root.relative_to(workspace_root)
    except ValueError:
        return (*directories, *_ancestor_config_dirs(crate_root))
    current = workspace_root
    for part in relative.parts:
        current /= part
        directories.append(current / ".cargo")
    return tuple(directories)


def _deduplicate_last(paths: cabc.Sequence[Path]) -> tuple[Path, ...]:
    """Return ``paths`` deduplicated, keeping each path's last position."""
    unique: dict[Path, None] = {}
    for path in paths:
        unique.pop(path, None)
        unique[path] = None
    return tuple(unique)


def _select_file(
    directory: Path,
    names: cabc.Sequence[str],
    *,
    workspace_root: Path | None = None,
    stage_exclude: cabc.Sequence[str] = (),
) -> Path | None:
    """Return the first regular, staged file among ``names`` in ``directory``.

    A path whose status cannot be read is returned rather than skipped, so the
    later read classifies it as unreadable instead of turning an inaccessible
    configuration file into absent configuration. A file staging excludes is
    skipped before the next spelling is considered, because Cargo would read
    the next spelling from the staged copy.

    Returns
    -------
    Path | None
        The first candidate Cargo would read, or :data:`None` when none exists.
    """
    for name in names:
        candidate = directory / name
        try:
            metadata = candidate.stat()
        except FileNotFoundError:
            continue
        except OSError:
            return candidate
        if not stat.S_ISREG(metadata.st_mode):
            continue
        if workspace_root is not None and _is_staged_out(
            workspace_root, candidate, stage_exclude
        ):
            continue
        return candidate
    return None


__all__ = [
    "CargoConfigLayer",
    "ConfigurationSearch",
    "CredentialFile",
    "FileReadStatus",
    "ProviderSpec",
    "discover_credential_file",
    "read_configuration_layers",
]
