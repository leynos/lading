"""Decide whether a bump may load the Cargo configuration it discovers.

Cargo layers configuration from the workspace root and its ancestors, the
ambient ``CARGO_HOME``, and every ``include`` those files name. Any of them can
replace a registry or install a ``credential-provider``, so the bump command
treats them as untrusted code until the caller opts in.

This module makes the trust decision explicit and auditable. Without consent the
run refuses any selected workspace-root configuration. With consent only the
canonical workspace root's own ``.cargo`` configuration and its validated
in-workspace includes are approved. Ancestor sources are refused by provenance,
whatever they resolve to; the ambient Cargo home is excluded by replacement (the
session runs the child with a private home, so it is neither loaded nor refused
for its contents); and the system directory is refused outright. The decision
records the digest of the exact bytes each
approved file was parsed from; the rechecks that keep it fresh live in
:mod:`lading.commands.bump_cargo_freshness`.

Examples
--------
>>> from pathlib import Path
>>> snapshot = CargoTrustSnapshot(
...     workspace_root=Path("/workspace"),
...     consent=False,
...     sources=(),
...     digests={},
...     absent_optionals=(),
...     candidates=None,
... )
>>> snapshot.consent
False
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_probe import (
    CargoConfigCandidates,
    ConfigSource,
    cargo_config_candidates,
)
from lading.commands.bump_cargo_config_sources import select_config
from lading.commands.bump_cargo_freshness import (
    SystemConfigProbe,
    probe_system_config,
    refuse_system_config,
)
from lading.commands.bump_cargo_freshness import (
    require_fresh_trust as require_fresh_trust,
)
from lading.utils.confinement import BumpPreflightError, relative_to_root

__all__ = [
    "CargoTrustSnapshot",
    "SystemConfigProbe",
    "establish_cargo_trust",
    "require_fresh_trust",
]

_LOGGER = logging.getLogger(__name__)

#: Roles an approved source may carry. ``ancestor`` and ``cargo-home`` are never
#: approvable, so a review approves only the workspace root and its includes.
_APPROVABLE_ROLES = frozenset({"workspace", "include"})


@dc.dataclass(frozen=True, slots=True)
class CargoTrustSnapshot:
    """The validated Cargo configuration decision for one bump run.

    Attributes
    ----------
    workspace_root : Path
        Canonical workspace root the decision was made for.
    consent : bool
        Whether the caller opted in to a reviewed workspace-root
        configuration.
    sources : tuple[ConfigSource, ...]
        The approved configuration files, outermost layer first.
    digests : cabc.Mapping[Path, str]
        Digest of the bytes each approved file was parsed from, keyed by the
        file's canonical path.
    absent_optionals : tuple[Path, ...]
        Optional include targets that were genuinely absent at decision time.
    candidates : CargoConfigCandidates | None
        The probed locations, retained so a freshness check can recompute the
        selected chain and catch a file that appeared after the decision.
    system_probe : SystemConfigProbe | None
        The callable the decision probed the system location with, reused by the
        freshness recheck so both observations agree. ``None`` reads the real
        ``/etc/cargo``.
    """

    workspace_root: Path
    consent: bool
    sources: tuple[ConfigSource, ...]
    digests: cabc.Mapping[Path, str]
    absent_optionals: tuple[Path, ...]
    candidates: CargoConfigCandidates | None = None
    system_probe: SystemConfigProbe | None = None


def establish_cargo_trust(
    workspace_root: Path,
    environ: cabc.Mapping[str, str],
    *,
    trust_workspace: bool,
    system_probe: SystemConfigProbe | None = None,
) -> CargoTrustSnapshot:
    """Return the validated Cargo configuration decision for ``workspace_root``.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root, Cargo's working directory for a bump.
    environ : cabc.Mapping[str, str]
        Ambient environment, kept for signature compatibility but not read: the
        call passes ``resolve_home=False``, so ``CARGO_HOME`` never selects a
        layer here. The ambient Cargo home is excluded by replacement, and the
        child process environment is built separately.
    trust_workspace : bool
        Whether the caller approved the workspace root's own configuration.
    system_probe : SystemConfigProbe | None
        Callable returning the configuration files a system directory holds.
        ``None`` reads the real ``/etc/cargo``; tests inject it.

    Returns
    -------
    CargoTrustSnapshot
        The approved files and their digests.

    Raises
    ------
    BumpPreflightError
        If a selected source is outside the approved boundary, a file cannot be
        read, includes are malformed, repeated, or cyclic, or the system
        location is present and cannot be cleared.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    refuse_system_config(probe_system_config if system_probe is None else system_probe)
    candidates = cargo_config_candidates(workspace_root, environ, resolve_home=False)
    # The ambient Cargo home is excluded by replacement: the session runs the
    # child with a private home, so nothing under the operator's home is loaded
    # or copied. Only the workspace chain is selected here.
    selection = select_config(candidates, include_home=False)
    approved = _approved_sources(
        workspace_root, selection.sources, trust_workspace=trust_workspace
    )
    snapshot = CargoTrustSnapshot(
        workspace_root=workspace_root,
        consent=trust_workspace,
        sources=approved,
        digests={source.path.resolve(): source.digest for source in approved},
        absent_optionals=selection.absent_optionals,
        candidates=candidates,
        system_probe=system_probe,
    )
    _log_decision(snapshot)
    return snapshot


def _approved_sources(
    workspace_root: Path,
    sources: cabc.Sequence[ConfigSource],
    *,
    trust_workspace: bool,
) -> tuple[ConfigSource, ...]:
    """Return the sources the caller has approved, or refuse the run.

    Returns
    -------
    tuple[ConfigSource, ...]
        The approved sources.

    Raises
    ------
    BumpPreflightError
        If any source lies outside the approved boundary.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by _require_applicable
    approved: list[ConfigSource] = []
    for source in sources:
        _require_applicable(workspace_root, source, trust_workspace=trust_workspace)
        approved.append(source)
    return tuple(approved)


def _require_applicable(
    workspace_root: Path,
    source: ConfigSource,
    *,
    trust_workspace: bool,
) -> None:
    """Raise unless ``source`` is inside the approved boundary.

    The check applies provenance first: an ``ancestor`` or ``cargo-home``
    source is refused whatever path it resolves to, because workspace consent
    covers only the workspace root's own layer and its includes. A ``workspace``
    or ``include`` source must also resolve inside the workspace, and either
    requires consent.

    Raises
    ------
    BumpPreflightError
        If ``source`` is an ancestor or other non-approvable role, resolves
        outside the workspace, or is the workspace layer or an include without
        consent.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    if source.role not in _APPROVABLE_ROLES:
        _raise_role(workspace_root, source)
    if _within_workspace(workspace_root, source.path) is None:
        _raise_outside(workspace_root, source)
    if not trust_workspace:
        _raise_withheld(source)


def _raise_withheld(source: ConfigSource) -> typ.NoReturn:
    """Raise the diagnostic for an approved-role source without consent.

    Raises
    ------
    BumpPreflightError
        Always. The message names the file and the consent flag.
    """
    origin = (
        f"included by {source.included_from}"
        if source.included_from is not None
        else "the workspace"
    )
    message = (
        f"bump refused the Cargo configuration {source.path} ({origin}); "
        "review it and rerun with --trust-workspace-cargo-config to load it."
    )
    raise BumpPreflightError(message)


def _within_workspace(workspace_root: Path, path: Path) -> Path | None:
    """Return ``path`` relative to ``workspace_root``, or :data:`None` outside it."""
    try:
        return relative_to_root(
            workspace_root, path.resolve(), key="cargo configuration", label="file"
        )
    except BumpPreflightError:
        return None


def _describe_origin(source: ConfigSource) -> str:
    """Return how Cargo selected ``source`` for a diagnostic.

    Returns
    -------
    str
        ``included from <file>`` for an include, else ``selected as <role>
        configuration``.
    """
    if source.included_from is not None:
        return f"included from {source.included_from}"
    return f"selected as {source.role} configuration"


def _raise_role(workspace_root: Path, source: ConfigSource) -> typ.NoReturn:
    """Raise the diagnostic for an ancestor or otherwise unapprovable source.

    Raises
    ------
    BumpPreflightError
        Always. The message names the file and its provenance.
    """
    origin = _describe_origin(source)
    message = (
        f"Cargo configuration {source.path} is {origin}, outside the only "
        f"layer a bump may approve for {workspace_root}. Remove it, or run the "
        "bump in a checkout whose ancestry carries no Cargo configuration."
    )
    raise BumpPreflightError(message)


def _raise_outside(workspace_root: Path, source: ConfigSource) -> typ.NoReturn:
    """Raise the diagnostic for a configuration file outside the workspace.

    Raises
    ------
    BumpPreflightError
        Always. The message names the file and where Cargo found it.
    """
    origin = _describe_origin(source)
    message = (
        f"Cargo configuration {source.path} is outside the workspace root "
        f"{workspace_root} ({origin}); a bump will not load it. Remove it or "
        "run the bump from a checkout whose ancestry carries no Cargo "
        "configuration."
    )
    raise BumpPreflightError(message)


def _log_decision(snapshot: CargoTrustSnapshot) -> None:
    """Emit the trust decision and provenance without any file contents."""
    mode = "trusted-workspace" if snapshot.consent else "confined"
    _LOGGER.info(
        "Cargo configuration trust: mode=%s approved=%d absent_optionals=%d",
        mode,
        len(snapshot.sources),
        len(snapshot.absent_optionals),
    )
    for source in snapshot.sources:
        _LOGGER.info(
            "Cargo configuration approved: role=%s path=%s included_from=%s",
            source.role,
            source.path,
            source.included_from,
        )
