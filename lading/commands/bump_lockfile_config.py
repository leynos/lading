"""Locate a Cargo lockfile-path override in the configuration Cargo layers.

Cargo accepts ``resolver.lockfile-path`` from a layered configuration file as
well as from ``CARGO_RESOLVER_LOCKFILE_PATH``. A configuration file may pull in
more files through its top-level ``include`` key, so planning must follow those
includes before it decides whether Cargo could write a lockfile the validated
plan does not name.

The file selection and include traversal live in
:mod:`lading.commands.bump_cargo_config_sources`, shared with the bump trust
preflight. This module adds the ``resolver.lockfile-path`` value checks and the
override rejection that planning calls, keeping every override concern together
and the standalone adapter's behaviour of inspecting the ambient Cargo home as
well as the workspace chain.
"""

import collections.abc as cabc
import os
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_sources import (
    ConfigSource,
    cargo_config_candidates,
    select_config,
)
from lading.utils.confinement import BumpPreflightError

if typ.TYPE_CHECKING:  # pragma: no cover - import-time typing aids only
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot

__all__ = [
    "approved_lockfile_override",
    "configured_lockfile_override",
    "reject_lockfile_override",
    "require_no_lockfile_override",
]

_LOCKFILE_PATH_KEY = "lockfile-path"
_RESOLVER_TABLE = "resolver"
_LOCKFILE_OVERRIDE_ENV_VAR = "CARGO_RESOLVER_LOCKFILE_PATH"


def reject_lockfile_override(
    environ: cabc.Mapping[str, str],
    workspace_root: Path,
) -> None:
    """Reject a Cargo lockfile-path override before planning.

    Parameters
    ----------
    environ : cabc.Mapping[str, str]
        Environment to inspect.
    workspace_root : Path
        Canonical workspace root, used to locate layered configuration files.

    Raises
    ------
    BumpPreflightError
        If the environment variable or a configuration file sets a non-empty
        lockfile path.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by the helper
    require_no_lockfile_override(environ, workspace_root, None)


def require_no_lockfile_override(
    environ: cabc.Mapping[str, str],
    workspace_root: Path,
    trust: CargoTrustSnapshot | None,
) -> None:
    """Reject a lockfile-path override from the environment or configuration.

    The variable is read from the given mapping; a standalone caller that omits
    it is honoured. Only a confined session (``trust`` set) strips the variable
    from its child, so its ambient value is checked too and still refused. The
    configuration check uses the approved sources under a trust decision.

    Raises
    ------
    BumpPreflightError
        If the environment variable or a configuration file sets a non-empty
        lockfile path.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    _reject_env_override(environ, trust)
    _reject_config_override(workspace_root, environ, trust)


def _reject_env_override(
    environ: cabc.Mapping[str, str],
    trust: CargoTrustSnapshot | None,
) -> None:
    """Reject a ``CARGO_RESOLVER_LOCKFILE_PATH`` override.

    Raises
    ------
    BumpPreflightError
        If the variable is set to a non-empty value.
    """
    override = environ.get(_LOCKFILE_OVERRIDE_ENV_VAR)
    if override is None and trust is not None:
        # Only a confined session strips the variable from its child; recover
        # the operator's ambient request so it is still refused.
        override = os.environ.get(_LOCKFILE_OVERRIDE_ENV_VAR)
    if override:
        message = (
            f"{_LOCKFILE_OVERRIDE_ENV_VAR} is set to {override!r}; unset it so "
            "Cargo writes the lockfiles the bump plan validated"
        )
        raise BumpPreflightError(message)


def _reject_config_override(
    workspace_root: Path,
    environ: cabc.Mapping[str, str],
    trust: CargoTrustSnapshot | None,
) -> None:
    """Reject a ``resolver.lockfile-path`` set in Cargo configuration.

    Raises
    ------
    BumpPreflightError
        If a configuration file sets a non-empty lockfile path.
    """
    found = (
        configured_lockfile_override(workspace_root, environ)
        if trust is None
        else approved_lockfile_override(trust)
    )
    if found is not None:
        config_path, configured = found
        message = (
            f"{config_path} sets resolver.lockfile-path to {configured!r}; "
            "remove it so Cargo writes the lockfiles the bump plan validated"
        )
        raise BumpPreflightError(message)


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
    return _last_declared_override(selection.sources)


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
    """
    return _last_declared_override(trust.sources)


def _last_declared_override(
    sources: cabc.Iterable[ConfigSource],
) -> tuple[Path, str] | None:
    """Return the effective non-empty override across ``sources``.

    The sources are ordered lowest precedence first and list an included file
    before the file that includes it, so keeping the last declaration observes
    the layer Cargo ranks highest. An empty declaration clears an earlier value.
    Each source already carries the document parsed from the same bytes as its
    digest, so the override is read from that approved observation rather than
    reopening the file and risking bytes the trust decision never saw.

    Returns
    -------
    tuple[Path, str] | None
        The file that supplied the effective non-empty value and the value, or
        ``None`` when no source sets one.
    """
    setting: tuple[Path, str] | None = None
    for source in sources:
        declared = _declared_path(source.document)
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
