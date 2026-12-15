"""Locate a Cargo lockfile-path override in the configuration Cargo layers.

Cargo accepts ``resolver.lockfile-path`` from a layered configuration file as
well as from ``CARGO_RESOLVER_LOCKFILE_PATH``. A configuration file may pull in
more files through its top-level ``include`` key, so planning must follow those
includes before it decides whether Cargo could write a lockfile the validated
plan does not name.

The file selection and include traversal live in
:mod:`lading.commands.bump_cargo_config_sources`, shared with the bump trust
preflight. This module only adds the ``resolver.lockfile-path`` value check on
top, and keeps the standalone adapter's behaviour of inspecting the ambient
Cargo home as well as the workspace chain.
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_sources import (
    cargo_config_candidates,
    load_config,
    select_config,
)

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot

__all__ = ["approved_lockfile_override", "configured_lockfile_override"]

_LOCKFILE_PATH_KEY = "lockfile-path"
_RESOLVER_TABLE = "resolver"


def configured_lockfile_override(
    workspace_root: Path,
    environ: cabc.Mapping[str, str],
) -> tuple[Path, str] | None:
    """Return the effective configured lockfile path and the file setting it.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root, used to locate layered configuration files.
    environ : cabc.Mapping[str, str]
        Environment used to resolve ``CARGO_HOME``.

    Returns
    -------
    tuple[Path, str] | None
        The file that supplied the effective non-empty value and the value
        itself, or ``None`` when no layer sets one.

    Raises
    ------
    BumpPreflightError
        If a configuration file or an included file cannot be read or parsed,
        an ``include`` entry is malformed, or includes form a cycle.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    selection = select_config(
        cargo_config_candidates(workspace_root, environ),
        include_home=True,
    )
    setting: tuple[Path, str] | None = None
    # The selection is ordered lowest precedence first and lists an included
    # file before the file that includes it, so assigning as we walk leaves the
    # effective value with the layer Cargo ranks highest.
    for source in selection.sources:
        declared = _declared_path(load_config(source.path))
        if declared is not None:
            setting = (source.path, declared)
    if setting is None or not setting[1]:
        return None
    return setting


def approved_lockfile_override(
    trust: CargoTrustSnapshot,
) -> tuple[Path, str] | None:
    """Return the effective lockfile path from the approved configuration only.

    A confined bump replaces the ambient Cargo home and refuses configuration
    outside the workspace, so Cargo will load only the approved sources. The
    override check must inspect the same set, not rediscover ambient files the
    session excludes.

    Parameters
    ----------
    trust : CargoTrustSnapshot
        The trust decision in force for this run.

    Returns
    -------
    tuple[Path, str] | None
        The approved file that supplied the effective non-empty value and the
        value, or ``None`` when the approved configuration sets no path.

    Raises
    ------
    BumpPreflightError
        If an approved file cannot be read or parsed.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by load_config
    setting: tuple[Path, str] | None = None
    # ``trust.sources`` is ordered lowest precedence first, so the last
    # assignment carries the effective value.
    for source in trust.sources:
        declared = _declared_path(load_config(source.path))
        if declared is not None:
            setting = (source.path, declared)
    if setting is None or not setting[1]:
        return None
    return setting


def _declared_path(document: cabc.Mapping[str, typ.Any]) -> str | None:
    """Return this file's top-level ``resolver.lockfile-path``, if declared."""
    match document.get(_RESOLVER_TABLE):
        case cabc.Mapping() as resolver:
            match resolver.get(_LOCKFILE_PATH_KEY):
                case str() as configured:
                    return configured
        case _:
            pass
    return None
