"""Cuprum catalogue for lading command execution.

This module defines the shared programme catalogue that registers all
external executables permitted within the lading package. Using a
centralized catalogue ensures consistent allowlist enforcement across
the codebase.

Migration context: This is Step 5.1 of the Cuprum migration. Subsequent
steps will migrate existing plumbum and subprocess code to use this
catalogue via ``scoped(catalogue=LADING_CATALOGUE)``.

The catalogue is staged but intentionally not yet wired into the execution
path: every production invocation still goes through
``lading.runtime.subprocess_runner``, which spawns processes directly. The
wiring lands with the Phase 5.2 production migration in ``docs/roadmap.md``,
which rewires the spawning backend behind the ``CommandRunner`` protocol onto
``scoped(catalogue=LADING_CATALOGUE)``; do not mistake this module for live
enforcement in the meantime. Task 5.1.4 selected the cuprum 0.2.0 beta, so the
keyword form above is the one that holds; the interface reference is §7 of
``docs/lading-design.md``.
"""

from cuprum import Program, ProgramCatalogue

# Programme objects for allowed executables
CARGO = Program("cargo")
GIT = Program("git")
SCCACHE = Program("sccache")

# Shared catalogue for all lading modules. External executables must be
# registered here before they can be invoked via cuprum's ``sh.make()``.
#
# - cargo: Required for workspace discovery (``cargo metadata``) and
#   publish operations (``cargo check``, ``cargo test``, ``cargo package``,
#   ``cargo publish``).
# - git: Required for the publish working-tree guard
#   (``git status --porcelain=v1 -z --untracked-files=normal
#   --ignore-submodules=none``) and end-to-end test infrastructure.
# - sccache: Queried for compiler-cache statistics by
#   ``lading publish --sccache-stats`` (issue #252); the binary invoked is the
#   one ``RUSTC_WRAPPER`` names.
LADING_CATALOGUE = ProgramCatalogue.from_programs(
    CARGO,
    GIT,
    SCCACHE,
    name="lading",
    documentation_locations=("docs/lading-design.md#command-execution-migration",),
)


def catalogue_for(program: Program) -> ProgramCatalogue:
    """Return the per-invocation catalogue authorizing ``program``.

    Cuprum authorizes a *program* and resolves it separately, so a run needs a
    catalogue that names exactly the program it is about to execute. The
    shared catalogue covers ``cargo``, ``git``, and ``sccache``, but not the
    absolute path a configured ``RUSTC_WRAPPER`` may name, and not the
    executables a test puts on ``PATH``. Deriving a catalogue from
    ``LADING_CATALOGUE`` keeps every shared program's project metadata while
    adding exactly the one program this invocation asked for -- it never
    permits "all programs".

    Parameters
    ----------
    program : Program
        The program this invocation will run, as the adapter registered it.

    Returns
    -------
    ProgramCatalogue
        A single-project catalogue covering the shared programmes and
        ``program``.

    Examples
    --------
    >>> catalogue_for(CARGO) is LADING_CATALOGUE
    True
    >>> sorted(catalogue_for(Program("/opt/bin/sccache")).allowlist) == sorted(
    ...     [*LADING_CATALOGUE.allowlist, "/opt/bin/sccache"]
    ... )
    True
    """
    members = frozenset(LADING_CATALOGUE.allowlist)
    if program in members:
        return LADING_CATALOGUE
    return ProgramCatalogue.from_programs(
        *sorted(members | {program}),
        name="lading",
        documentation_locations=("docs/lading-design.md#command-execution-migration",),
    )


__all__ = ["CARGO", "GIT", "LADING_CATALOGUE", "SCCACHE", "catalogue_for"]
