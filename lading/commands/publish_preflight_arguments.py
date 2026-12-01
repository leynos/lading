"""Construct the Cargo commands used by publication pre-flight.

Combine common target and environment settings with Cargo check and
test arguments, including test exclusions and compiletest externs.
The pre-flight executor runs the resulting commands.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

if typ.TYPE_CHECKING:
    from lading.config import CompiletestExtern


@dc.dataclass(frozen=True, slots=True)
class _CargoPreflightOptions:
    """Options controlling how cargo pre-flight commands are invoked."""

    extra_args: cabc.Sequence[str]
    test_excludes: cabc.Sequence[str] = ()
    unit_tests_only: bool = False
    env: cabc.Mapping[str, str] | None = None
    diagnostics_tail_lines: int | None = None
    redact: cabc.Callable[[str], str] = str


def _resolve_extern_path(workspace_root: Path, raw_path: str) -> Path:
    """Return ``raw_path`` resolved relative to ``workspace_root`` when needed."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = workspace_root / candidate
    return candidate.expanduser().resolve(strict=False)


def _apply_compiletest_externs(
    env: cabc.Mapping[str, str],
    externs: tuple[CompiletestExtern, ...],
    *,
    workspace_root: Path,
) -> dict[str, str]:
    """Return ``env`` with compiletest externs appended to ``RUSTFLAGS``."""
    if not externs:
        return dict(env)
    updated = dict(env)
    flags = " ".join(
        f"--extern {extern.crate}={_resolve_extern_path(workspace_root, extern.path)}"
        for extern in externs
    ).strip()
    if not flags:
        return updated
    previous = updated.get("RUSTFLAGS", "").strip()
    updated["RUSTFLAGS"] = " ".join(filter(None, (previous, flags)))
    return updated


def _compose_preflight_arguments(
    target_dir: Path, *, include_all_targets: bool
) -> tuple[str, ...]:
    """Build the ordered argument tuple shared by pre-flight cargo commands."""
    arguments = ["--workspace"]
    if include_all_targets:
        arguments.append("--all-targets")
    arguments.append(f"--target-dir={target_dir}")
    return tuple(arguments)


def _preflight_argument_sets(
    target_dir: Path, *, unit_tests_only: bool
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return argument tuples for cargo check and cargo test pre-flight calls."""
    check_arguments = _compose_preflight_arguments(target_dir, include_all_targets=True)
    test_arguments = _compose_preflight_arguments(
        target_dir, include_all_targets=not unit_tests_only
    )
    return check_arguments, test_arguments


def _normalize_test_excludes(entries: cabc.Sequence[str]) -> tuple[str, ...]:
    """Return sorted, deduplicated, trimmed crate names for ``--exclude`` flags."""
    return tuple(sorted({crate.strip() for crate in entries if crate.strip()}))


def _build_test_arguments(
    base_arguments: list[str], options: _CargoPreflightOptions
) -> list[str]:
    """Return cargo test arguments derived from ``options``."""
    arguments = list(base_arguments)
    for crate_name in _normalize_test_excludes(options.test_excludes):
        # Sorted unique values keep cargo invocations deterministic for tests/logging.
        arguments.extend(("--exclude", crate_name))
    if options.unit_tests_only:
        arguments.extend(("--lib", "--bins"))
    return arguments
