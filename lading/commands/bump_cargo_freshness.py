"""Recheck that the Cargo configuration Cargo will load is still approved.

Cargo configuration can change after the trust decision and before a later
Cargo launch: an approved file can be edited, a new one can appear in the
workspace or an ancestor directory, and a recorded absent optional include can
become active. This module owns the rechecks that catch those, plus the system
location probe shared by the initial decision and the rechecks, so a file that
changed or appeared cannot reach Cargo unrecorded.

Examples
--------
>>> require_fresh_trust
<function require_fresh_trust at ...>
"""

import collections.abc as cabc
import stat
import typing as typ
from pathlib import Path

from lading.commands.bump_cargo_config_probe import (
    CargoConfigCandidates,
    ConfigSource,
    SelectedConfig,
    examine_or_none,
)
from lading.commands.bump_cargo_config_sources import select_config
from lading.utils.confinement import BumpPreflightError

if typ.TYPE_CHECKING:  # pragma: no cover - typing aid only
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot

type SystemConfigProbe = cabc.Callable[[Path], tuple[Path, ...]]
"""Return the configuration files a system directory contributes."""

__all__ = [
    "SystemConfigProbe",
    "probe_system_config",
    "refuse_system_config",
    "require_fresh_trust",
]

#: Unix system directory Cargo may probe for configuration. The issue's
#: reference nightly is a validation target rather than a runtime requirement,
#: so the directory is treated as a conservative policy check: present means
#: refuse, absent means there is nothing to load.
_SYSTEM_CONFIG = Path("/etc")


def refuse_system_config(system_probe: SystemConfigProbe) -> None:
    """Refuse the run when the system directory contributes configuration.

    Parameters
    ----------
    system_probe : SystemConfigProbe
        Callable returning the configuration files a system directory holds.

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
            "system Cargo configuration is present and cannot be load-approved "
            f"for a bump: {found[0]}. Remove it, or run the bump where no "
            "system Cargo configuration exists."
        )
        raise BumpPreflightError(message)


def probe_system_config(system_root: Path) -> tuple[Path, ...]:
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
        status = examine_or_none(candidate, follow_links=False, subject="system config")
        if status is None:
            continue
        if not stat.S_ISREG(status.st_mode):
            message = f"system Cargo configuration is not a regular file: {candidate}"
            raise BumpPreflightError(message)
        found.append(candidate)
    return tuple(found)


def require_fresh_trust(
    snapshot: CargoTrustSnapshot,
    *,
    system_probe: SystemConfigProbe | None = None,
) -> None:
    """Raise if the selected configuration changed since the decision.

    The check re-probes the system location, recomputes the selected chain from
    the recorded candidates, and confirms each recorded absent optional include
    is still absent. Recomputing the chain is what catches a configuration file
    created after the decision, which a check over only the recorded sources
    would miss. It is called before every Cargo spawn and before a commit, so a
    file that changed or appeared on disk cannot reach Cargo unrecorded.

    Parameters
    ----------
    snapshot : CargoTrustSnapshot
        The decision recorded before the first Cargo launch.
    system_probe : SystemConfigProbe | None
        Callable returning the configuration files a system directory holds.
        ``None`` reuses the probe the decision recorded, falling back to the
        real ``/etc/cargo`` when the snapshot has none.

    Raises
    ------
    BumpPreflightError
        If a new system configuration appears, the selected chain differs from
        the recorded one, an approved file changed or vanished, or an absent
        optional include became active.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    probe = system_probe if system_probe is not None else snapshot.system_probe
    refuse_system_config(probe_system_config if probe is None else probe)
    if snapshot.candidates is not None:
        _require_unchanged_chain(snapshot, snapshot.candidates)
    _require_absent_optionals_still_absent(snapshot.absent_optionals)


def _require_absent_optionals_still_absent(
    absent_optionals: cabc.Sequence[Path],
) -> None:
    """Raise if a recorded absent optional include has since appeared.

    Raises
    ------
    BumpPreflightError
        If any recorded absent optional include now exists.
    """
    for option in absent_optionals:
        if option.exists():
            message = _drift_message(
                f"an optional Cargo configuration include {option} appeared "
                "during the bump"
            )
            raise BumpPreflightError(message)


def _drift_message(detail: str) -> str:
    """Return a drift refusal that also names the lockfile repair step.

    A drift refusal can arrive after manifests were already rewritten. A plain
    "re-run the bump" would then mislead, because a same-version rerun finds no
    manifest change and skips lockfile regeneration, reporting success with a
    stale lockfile. The message therefore names the repair command as well.

    Parameters
    ----------
    detail : str
        What changed, without a trailing period.

    Returns
    -------
    str
        The full operator-facing message.
    """
    return (
        f"{detail}. Refusing the next Cargo launch. The manifests may already "
        "carry the target version, so a same-version rerun will not regenerate "
        "the lockfile. Re-run the bump after clearing the change, then repair "
        "any planned lockfile with: cargo update --workspace --manifest-path "
        "<manifest>"
    )


def _require_unchanged_chain(
    snapshot: CargoTrustSnapshot,
    candidates: CargoConfigCandidates,
) -> None:
    """Raise when the recomputed selection differs from the recorded one.

    Provenance is compared as well as bytes: a fresh source is matched to the
    recorded entry with the same role and path spelling, so an ancestor symlink
    that resolves to the approved file, or an approved symlink retargeted to a
    byte-identical external file, is refused even though the resolved path and
    digest coincide.

    Raises
    ------
    BumpPreflightError
        If the fresh selection names a file the snapshot did not record, omits
        a recorded one, changes a source's provenance, or finds a recorded file
        whose bytes changed. A file that became unreadable or unparsable is also
        reported with the lockfile repair step, because the refusal can arrive
        after manifests were already rewritten.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by helpers
    fresh = _reselect(candidates)
    recorded = {(source.role, source.path): source for source in snapshot.sources}
    for source in fresh.sources:
        _require_matching_source(source, recorded, snapshot.digests)
    _require_none_removed(snapshot, fresh)


def _require_none_removed(snapshot: CargoTrustSnapshot, fresh: SelectedConfig) -> None:
    """Raise if a recorded configuration file is no longer selected.

    Raises
    ------
    BumpPreflightError
        If a recorded source's resolved path is absent from the fresh selection.
    """
    fresh_resolved = {source.path.resolve() for source in fresh.sources}
    removed = {s.path.resolve() for s in snapshot.sources} - fresh_resolved
    if removed:
        missing = min(removed)
        message = _drift_message(
            f"approved Cargo configuration {missing} disappeared during the bump"
        )
        raise BumpPreflightError(message)


def _reselect(candidates: CargoConfigCandidates) -> SelectedConfig:
    """Recompute the selection, naming the repair step on a read failure.

    Returns
    -------
    SelectedConfig
        The freshly selected configuration.

    Raises
    ------
    BumpPreflightError
        If a file became unreadable or unparsable, reported with the lockfile
        repair step because the refusal can follow a manifest rewrite.
    """
    try:
        return select_config(candidates, include_home=False)
    except BumpPreflightError as exc:
        # A configuration file that became invalid TOML after the manifest
        # commit would otherwise stop the bump without naming the repair step.
        raise BumpPreflightError(_drift_message(str(exc))) from exc


def _require_matching_source(
    source: ConfigSource,
    recorded: cabc.Mapping[tuple[str, Path], ConfigSource],
    approved_canonical: cabc.Mapping[Path, str],
) -> None:
    """Raise unless ``source`` matches a recorded entry by provenance and bytes.

    The fresh source's *current* canonical path must be one the decision
    recorded, so a file swapped for a symlink to a byte-identical external file
    is refused: its new canonical is absent from ``approved_canonical``, which
    was keyed by the canonical recorded at approval.

    Raises
    ------
    BumpPreflightError
        If the source has no recorded counterpart, its provenance or canonical
        destination changed, or its bytes changed.
    """
    prior = recorded.get((source.role, source.path))
    canonical = source.path.resolve()
    if prior is None or canonical not in approved_canonical:
        message = _drift_message(
            f"Cargo configuration {source.path} changed destination or "
            "became active during the bump"
        )
        raise BumpPreflightError(message)
    if source.digest != prior.digest:
        message = _drift_message(
            f"approved Cargo configuration {source.path} changed during the bump"
        )
        raise BumpPreflightError(message)
