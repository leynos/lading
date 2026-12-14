"""Decide whether a bump may load the Cargo configuration it discovers.

Cargo layers configuration from the workspace root and its ancestors, the
ambient ``CARGO_HOME``, and every ``include`` those files name. Any of them can
replace a registry or install a ``credential-process``, so the bump command
treats them as untrusted code until the caller opts in.

This module makes the trust decision explicit and auditable. Without consent the
run refuses any selected file outside the workspace root, and refuses a
workspace-root configuration too. With consent only the canonical workspace
root's own ``.cargo`` configuration and its validated in-workspace includes are
approved; ancestor, Cargo-home, and system files stay refused. The decision
records a content digest for every approved file and every genuinely absent
optional include, so the process can prove later that neither changed while a
bump was running.

Examples
--------
>>> from pathlib import Path
>>> snapshot = CargoTrustSnapshot(
...     workspace_root=Path("/workspace"),
...     consent=False,
...     sources=(),
...     digests={},
...     absent_optionals=(),
... )
>>> snapshot.consent
False
"""

import collections.abc as cabc
import dataclasses as dc
import hashlib
import logging
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_sources import (
    ConfigSource,
    cargo_config_candidates,
    select_config,
)
from lading.utils.confinement import BumpPreflightError, relative_to_root

type SystemConfigProbe = cabc.Callable[[Path], tuple[Path, ...]]
"""Return the configuration files a system directory contributes."""

__all__ = [
    "CargoTrustSnapshot",
    "SystemConfigProbe",
    "establish_cargo_trust",
    "reject_config_write_overlap",
    "require_fresh_trust",
]

_LOGGER = logging.getLogger(__name__)

#: Unix system directory Cargo may probe for configuration. The issue's
#: reference nightly is a validation target rather than a runtime requirement,
#: so the directory is treated as a conservative policy check: present means
#: refuse, absent means there is nothing to load.
_SYSTEM_CONFIG = Path("/etc")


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
        Content digest for each approved file, keyed by canonical path.
    absent_optionals : tuple[Path, ...]
        Optional include targets that were genuinely absent at decision time.
    """

    workspace_root: Path
    consent: bool
    sources: tuple[ConfigSource, ...]
    digests: cabc.Mapping[Path, str]
    absent_optionals: tuple[Path, ...]

    @property
    def approved_paths(self) -> tuple[Path, ...]:
        """The approved configuration files in selection order.

        Returns
        -------
        tuple[Path, ...]
            Every approved file.
        """
        return tuple(source.path for source in self.sources)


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
        Ambient environment, read for ``CARGO_HOME`` only. The child process
        environment is built separately; this decision uses the ambient map so
        it inspects the same layers the operator sees.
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
        read, includes are malformed or cyclic, or the system location is
        present and cannot be cleared.
    """
    _refuse_system_config(
        _probe_system_config if system_probe is None else system_probe
    )
    candidates = cargo_config_candidates(workspace_root, environ)
    # The ambient Cargo home is excluded by replacement: the session runs the
    # child with a private home, so nothing under the operator's home is loaded
    # or copied. Only the workspace chain is selected here.
    selection = select_config(candidates, include_home=False)
    approved = _approved_sources(
        workspace_root, selection.sources, trust_workspace=trust_workspace
    )
    digests = {source.path.resolve(): _digest(source.path) for source in approved}
    snapshot = CargoTrustSnapshot(
        workspace_root=workspace_root,
        consent=trust_workspace,
        sources=approved,
        digests=digests,
        absent_optionals=selection.absent_optionals,
    )
    _log_decision(snapshot)
    return snapshot


def _refuse_system_config(system_probe: SystemConfigProbe) -> None:
    """Refuse the run when the system directory contributes configuration.

    Raises
    ------
    BumpPreflightError
        If the system probe reports any file, or cannot rule the location out.
    """
    try:
        found = system_probe(_SYSTEM_CONFIG)
    except OSError as exc:
        message = (
            "cannot rule out a system Cargo configuration under "
            f"{_SYSTEM_CONFIG / 'cargo'}: {exc}"
        )
        raise BumpPreflightError(message) from exc
    if found:
        message = (
            f"system Cargo configuration is present and cannot be load-approved "
            f"for a bump: {found[0]}. Remove it, or run the bump where no "
            "system Cargo configuration exists."
        )
        raise BumpPreflightError(message)


def _probe_system_config(system_root: Path) -> tuple[Path, ...]:
    """Return the Cargo configuration files a system root contributes.

    Parameters
    ----------
    system_root : Path
        Root such as ``/etc`` under which Cargo would read ``cargo/config``.

    Returns
    -------
    tuple[Path, ...]
        Each regular ``cargo/config`` or ``cargo/config.toml`` present, in the
        precedence Cargo applies. An empty tuple means the location is clear.

    Raises
    ------
    BumpPreflightError
        If a candidate exists but is not a regular file, so its contents cannot
        be ruled out.
    """
    cargo_dir = system_root / "cargo"
    found: list[Path] = []
    for name in ("config", "config.toml"):
        candidate = cargo_dir / name
        try:
            status = candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            message = f"cannot examine system Cargo configuration {candidate}: {exc}"
            raise BumpPreflightError(message) from exc
        if not candidate.is_file() or candidate.is_symlink():
            message = f"system Cargo configuration is not a regular file: {candidate}"
            raise BumpPreflightError(message)
        found.append(candidate)
    return tuple(found)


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
    """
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

    Raises
    ------
    BumpPreflightError
        If ``source`` is outside the workspace root, or it is a workspace file
        and the caller has not consented.
    """
    if _within_workspace(workspace_root, source.path) is None:
        _raise_outside(workspace_root, source)
    if not trust_workspace:
        message = (
            f"bump refused the workspace Cargo configuration {source.path} "
            f"({source.role}); review it and rerun with "
            "--trust-workspace-cargo-config to load it."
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


def _raise_outside(workspace_root: Path, source: ConfigSource) -> typ.NoReturn:
    """Raise the diagnostic for a configuration file outside the workspace.

    Raises
    ------
    BumpPreflightError
        Always. The message names the file and where Cargo found it.
    """
    origin = (
        f"included from {source.included_from}"
        if source.included_from is not None
        else f"selected as {source.role} configuration"
    )
    message = (
        f"Cargo configuration {source.path} is outside the workspace root "
        f"{workspace_root} ({origin}); a bump will not load it. Remove it or "
        "run the bump in a checkout whose ancestry and Cargo home carry no "
        "Cargo configuration."
    )
    raise BumpPreflightError(message)


def require_fresh_trust(
    snapshot: CargoTrustSnapshot,
    *,
    system_probe: SystemConfigProbe = _probe_system_config,
) -> None:
    """Raise if the approved configuration changed since the decision.

    The check re-probes the system location, re-reads every approved file, and
    confirms each recorded absent optional include is still absent. It is
    called before every Cargo spawn and before a commit, so a file that changed
    on disk cannot reach Cargo unrecorded.

    Parameters
    ----------
    snapshot : CargoTrustSnapshot
        The decision recorded before the first Cargo launch.
    system_probe : SystemConfigProbe
        Callable returning the configuration files a system directory holds.

    Raises
    ------
    BumpPreflightError
        If a new system configuration appears, an approved file changed or
        vanished, or an absent optional include became active.
    """
    _refuse_system_config(system_probe)
    for source in snapshot.sources:
        canonical = source.path.resolve()
        if not source.path.is_file():
            message = (
                f"approved Cargo configuration {source.path} disappeared during "
                "the bump; re-run the bump to rebuild the trust decision"
            )
            raise BumpPreflightError(message)
        if _digest(source.path) != snapshot.digests[canonical]:
            message = (
                f"approved Cargo configuration {source.path} changed during the "
                "bump; re-run the bump to rebuild the trust decision"
            )
            raise BumpPreflightError(message)
    for option in snapshot.absent_optionals:
        if option.exists():
            message = (
                f"an optional Cargo configuration include {option} appeared "
                "during the bump; re-run the bump to rebuild the trust decision"
            )
            raise BumpPreflightError(message)


def reject_config_write_overlap(
    snapshot: CargoTrustSnapshot,
    targets: cabc.Iterable[Path],
) -> None:
    """Refuse a write plan that would modify a configuration input.

    A bump rewrites manifests and documentation, never Cargo configuration.
    A planned target that lands on an approved file, or on a recorded absent
    optional include, would change what Cargo loads, so the plan is rejected
    before it is committed.

    Parameters
    ----------
    snapshot : CargoTrustSnapshot
        The trust decision in force for this run.
    targets : cabc.Iterable[Path]
        Every path the plan intends to write.

    Raises
    ------
    BumpPreflightError
        If a target is an approved file or a recorded absent optional include.
    """
    protected = {source.path.resolve() for source in snapshot.sources}
    protected.update(option.resolve() for option in snapshot.absent_optionals)
    for target in targets:
        if target.resolve() in protected:
            message = (
                f"the bump write plan targets the Cargo configuration "
                f"{target}, which the trust decision governs; refusing to "
                "change configuration the run was approved to load"
            )
            raise BumpPreflightError(message)


def _digest(path: Path) -> str:
    """Return the SHA-256 digest of ``path``'s bytes.

    Returns
    -------
    str
        Lowercase hexadecimal digest.

    Raises
    ------
    BumpPreflightError
        If the file cannot be read.
    """
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        message = f"cannot read Cargo configuration {path}: {exc}"
        raise BumpPreflightError(message) from exc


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
