"""Output formatting for the ``lading bump`` command.

This module turns bump command results into human-readable CLI messages. Callers
provide a :class:`BumpChanges` record, the target version, dry-run state, and
workspace root, then receive the exact multi-line string that should be printed
to the terminal. The module is consumed by ``lading.commands.bump`` and is not a
general-purpose formatting API.

Classes
-------
BumpChanges
    Public value object describing updated manifests, documentation files,
    transposed readmes, and lockfiles.

Functions
---------
_format_result_message
    Primary entry point. Assembles the final multi-line result string from
    a ``BumpChanges`` instance, the target version string, a dry-run flag,
    and the workspace root used to relativise displayed paths.

Notes
-----
Internal helpers ``_build_changes_description``, ``_format_no_changes_message``,
``_format_header``, ``_format_manifest_path``, and ``_has_changes`` are not part
of the public API.

This module is the sole owner of ``BumpChanges`` and bump result-message
formatting (issue #95); no other module may re-declare them.
"""

import collections.abc as cabc
import dataclasses as dc
import enum

# ``Path`` is imported at runtime (not under ``TYPE_CHECKING``) so CrossHair can
# resolve the annotations on the pure helpers when model-checking their
# contracts (issue #95). ``ruff`` TC003 is intentionally ignored for this file's
# stdlib type-only imports.
from pathlib import Path

from lading.commands.bump_lockfile_bypass import BypassedLockfile
from lading.commands.bump_preview import DocumentationPreview as DocumentationPreview
from lading.commands.bump_preview import RemainingReference as RemainingReference

_SINGLE_CHANGE_CATEGORY_COUNT = 1
_PAIRED_CHANGE_CATEGORY_COUNT = 2
_ROOT_LOCKFILE = "Cargo.lock"


class LockfileStage(enum.Enum):
    """What the lockfile stage did, or would do, for one bump run.

    The three members are mutually exclusive outcomes the no-change message can
    report, so a re-run can say whether the lockfile work happened at all
    instead of implying the whole bump was finished.
    """

    REGENERATED = enum.auto()
    """Lockfile regeneration ran and reported destinations."""

    SKIPPED = enum.auto()
    """Regeneration is enabled, but no manifest changed, so it was skipped."""

    DISABLED = enum.auto()
    """Configuration or a flag turned lockfile regeneration off."""


@dc.dataclass(frozen=True, slots=True)
class BumpChanges:
    """Collection of files altered by a bump run.

    The dataclass is frozen and slot-based, so callers receive an immutable,
    compact record that can be passed safely between bump processing and output
    formatting.

    Attributes
    ----------
    manifests : Sequence[Path]
        Cargo manifests updated by the bump run.
    documents : Sequence[Path]
        Documentation files updated by TOML snippet rewriting.
    lockfiles : Sequence[Path]
        Cargo lockfiles regenerated after manifest updates.
    transposed_readmes : Sequence[Path]
        Crate README files adopted from the workspace README.
    document_previews : Sequence[DocumentationPreview]
        Exact original and proposed text for each rewritten documentation
        file, in preparation order. Empty when no documentation file changed.
    bypassed : Sequence[BypassedLockfile]
        Discovered tracked lockfiles that Cargo did not regenerate because
        their manifest belongs to another workspace, each paired with the
        lockfile Cargo reads instead. They annotate the body without counting
        as a change category, so a run that changed nothing still renders the
        no-change message.
    documentation_checked : int
        How many documentation files the pass examined, whether or not they
        changed. Zero when the pass did not run.
    remaining_references : Sequence[RemainingReference]
        Previous-version references the pass left in place for review.
    lockfile_stage : LockfileStage
        What the lockfile stage did, or would do.
    """

    manifests: cabc.Sequence[Path] = ()
    documents: cabc.Sequence[Path] = ()
    lockfiles: cabc.Sequence[Path] = ()
    transposed_readmes: cabc.Sequence[Path] = ()
    document_previews: cabc.Sequence[DocumentationPreview] = ()
    bypassed: cabc.Sequence[BypassedLockfile] = ()
    documentation_checked: int | None = None
    remaining_references: cabc.Sequence[RemainingReference] = ()
    lockfile_stage: LockfileStage = LockfileStage.DISABLED


@dc.dataclass(frozen=True, slots=True)
class _ChangeCounts:
    """Number of changed files in each bump output category."""

    manifests: int = 0
    documents: int = 0
    readmes: int = 0
    lockfiles: int = 0


def _change_counts(changes: BumpChanges) -> _ChangeCounts:
    """Return the per-category counts that drive the summary text."""
    return _ChangeCounts(
        manifests=len(changes.manifests),
        documents=len(changes.documents),
        readmes=len(changes.transposed_readmes),
        lockfiles=len(changes.lockfiles),
    )


def _has_change_counts(counts: _ChangeCounts) -> bool:
    """Return True when at least one category has a non-zero count."""
    return any((
        counts.manifests,
        counts.documents,
        counts.readmes,
        counts.lockfiles,
    ))


def _build_changes_description(counts: _ChangeCounts) -> str:
    """Build a human-readable description of changed files.

    CrossHair contracts (issue #95); model-check with ``make crosshair``. The
    parameter is a count record rather than ``BumpChanges`` because the pinned
    CrossHair cannot build proxies for the ``Path`` values nested inside
    ``DocumentationPreview``; counts let it explore every non-empty category.

    pre: min(counts.manifests, counts.documents, counts.readmes, counts.lockfiles) >= 0
    pre: _has_change_counts(counts)
    post: len(__return__) > 0
    post: " and and " not in __return__
    """
    parts: list[str] = []
    if counts.manifests:
        parts.append(f"{counts.manifests} manifest(s)")
    if counts.documents:
        parts.append(f"{counts.documents} documentation file(s)")
    if counts.readmes:
        parts.append(f"{counts.readmes} readme file(s)")
    if counts.lockfiles:
        parts.append(f"{counts.lockfiles} lockfile(s)")
    if len(parts) == _SINGLE_CHANGE_CATEGORY_COUNT:
        return parts[0]
    if len(parts) == _PAIRED_CHANGE_CATEGORY_COUNT:
        return " and ".join(parts)
    return f"{', '.join(parts[:-1])}, and {parts[-1]}"


def _format_no_changes_message(
    target_version: str,
    *,
    dry_run: bool,
    documentation_checked: int | None = None,
    lockfile_stage: LockfileStage = LockfileStage.DISABLED,
) -> str:
    """Format message when no changes are required.

    Parameters
    ----------
    target_version : str
        Version the manifests already carry.
    dry_run : bool
        Whether the run previewed rather than applied changes.
    documentation_checked : int | None
        Documentation files the pass examined. ``None`` omits the clause for a
        caller that never ran the pass; ``0`` still reports that the pass ran
        and matched no documentation file.
    lockfile_stage : LockfileStage
        What the lockfile stage did, or would do.

    Returns
    -------
    str
        The no-change sentence plus the stage disclosure when a pass ran.
    """
    no_change = f"No manifest changes required; all versions already {target_version}."
    message = f"Dry run; no{no_change[2:]}" if dry_run else no_change
    if documentation_checked is None:
        return message
    return (
        f"{message} Documentation pass checked {documentation_checked} file(s); "
        f"{_lockfile_clause(lockfile_stage)}"
    )


def _lockfile_clause(stage: LockfileStage) -> str:
    """Return the no-change sentence's lockfile-stage clause.

    ``REGENERATED`` is named explicitly even though the no-change path cannot
    reach it today: a manifest change is what makes the plan carry lockfile
    destinations, and a manifest change means the caller does not take the
    no-change path. Naming it keeps a future stage from falling through a
    wildcard and silently borrowing another stage's wording.

    Returns
    -------
    str
        A clause that reads as a continuation of the documentation clause.
    """
    match stage:
        case LockfileStage.SKIPPED:
            return "lockfile regeneration skipped because no manifest changed."
        case LockfileStage.DISABLED:
            return "lockfile regeneration disabled."
        case LockfileStage.REGENERATED:
            return "lockfile regeneration reported destinations."


def _format_remaining_references(
    changes: BumpChanges,
    workspace_root: Path,
) -> list[str]:
    """Return the advisory lines for ``changes``, grouped by version.

    Parameters
    ----------
    changes : BumpChanges
        The bump report, whose ``remaining_references`` may be empty.
    workspace_root : Path
        Workspace root used to render workspace-relative paths.

    Returns
    -------
    list[str]
        An empty list when nothing survived, otherwise a blank-line-prefixed
        block of one heading per version followed by ``- path:line`` rows.

    Examples
    --------
    >>> from pathlib import Path
    >>> changes = BumpChanges(
    ...     remaining_references=(
    ...         RemainingReference(path=Path("/ws/README.md"), line=3, version="1.0.0"),
    ...     )
    ... )
    >>> _format_remaining_references(changes, Path("/ws"))
    ['', 'Remaining references to 1.0.0 (review by hand):', '- README.md:3']
    """
    if not changes.remaining_references:
        return []
    grouped: dict[str, list[RemainingReference]] = {}
    for reference in changes.remaining_references:
        grouped.setdefault(reference.version, []).append(reference)
    lines = [""]
    for version in sorted(grouped):
        lines.append(f"Remaining references to {version} (review by hand):")
        for reference in grouped[version]:
            relative = _format_manifest_path(reference.path, workspace_root)
            lines.append(f"- {relative}:{reference.line}")
    return lines


def _format_header(description: str, target_version: str, *, dry_run: bool) -> str:
    """Format the summary header line.

    CrossHair contracts (issue #95); model-check with ``make crosshair``.

    post: __return__.endswith(":")
    post: target_version in __return__
    post: description in __return__
    """
    if dry_run:
        return f"Dry run; would update version to {target_version} in {description}:"
    return f"Updated version to {target_version} in {description}:"


def _has_changes(changes: BumpChanges) -> bool:
    """Return True when a bump run changed at least one file category."""
    return _has_change_counts(_change_counts(changes))


def _format_result_message(
    changes: BumpChanges,
    target_version: str,
    *,
    dry_run: bool,
    workspace_root: Path,
) -> str:
    """Summarise the bump outcome for CLI presentation."""
    advisory = _format_remaining_references(changes, workspace_root)
    if not _has_changes(changes):
        message = _format_no_changes_message(
            target_version,
            dry_run=dry_run,
            documentation_checked=changes.documentation_checked,
            lockfile_stage=changes.lockfile_stage,
        )
        return "\n".join([message, *advisory])

    description = _build_changes_description(_change_counts(changes))
    header = _format_header(description, target_version, dry_run=dry_run)
    formatted_paths = [
        f"- {_format_manifest_path(manifest_path, workspace_root)}"
        for manifest_path in changes.manifests
    ]
    formatted_paths.extend(
        f"- {_format_manifest_path(document_path, workspace_root)} (documentation)"
        for document_path in changes.documents
    )
    formatted_paths.extend(
        f"- {_format_manifest_path(readme_path, workspace_root)} (readme)"
        for readme_path in changes.transposed_readmes
    )
    formatted_paths.extend(
        f"- {_format_manifest_path(lockfile_path, workspace_root)} (lockfile)"
        for lockfile_path in changes.lockfiles
    )
    formatted_paths.extend(
        _format_bypassed_lockfile(entry, workspace_root)
        for entry in sorted(changes.bypassed, key=lambda item: item.lockfile.as_posix())
    )
    return "\n".join([header, *formatted_paths, *advisory])


def _format_bypassed_lockfile(entry: BypassedLockfile, workspace_root: Path) -> str:
    """Return the body line naming a lockfile Cargo did not regenerate.

    A member of the root workspace resolves to the root ``Cargo.lock`` and
    keeps the concise wording. A member of a nested workspace names that
    workspace's own lockfile, so the reader is not told to look at the root
    file Cargo never reads for it.
    """
    displayed = _format_manifest_path(entry.lockfile, workspace_root)
    reads = _format_manifest_path(entry.workspace_lockfile, workspace_root)
    if reads == _ROOT_LOCKFILE:
        detail = "member of the root workspace; Cargo reads Cargo.lock"
    else:
        owner = _format_manifest_path(entry.workspace_lockfile.parent, workspace_root)
        detail = f"member of the {owner} workspace; Cargo reads {reads}"
    return f"- {displayed} (lockfile, not regenerated: {detail})"


def _format_manifest_path(manifest_path: Path, workspace_root: Path) -> str:
    """Return ``manifest_path`` relative to ``workspace_root`` when possible.

    CrossHair contracts (issue #95); model-check with ``make crosshair``.

    post: isinstance(__return__, str)

    Falls back to returning ``manifest_path`` exactly as given, unmodified,
    when it cannot be made relative to ``workspace_root``.
    """
    try:
        relative = manifest_path.relative_to(workspace_root)
    except ValueError:
        return str(manifest_path)
    return str(relative)
