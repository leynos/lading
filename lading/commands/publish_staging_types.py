"""Describe the staged workspace and its eventual cleanup outcome.

PublishPreparation identifies the copy used by the pipeline.
StagedWorkspace carries the removal result once its context exits,
and the summary formatter reports the resulting state.
"""

import dataclasses as dc
from pathlib import Path


@dc.dataclass(frozen=True, slots=True)
class PublishPreparation:
    """Details about the staged workspace copy.

    Attributes
    ----------
    staging_root : Path
        Root of the copied workspace used by publication commands.
    """

    staging_root: Path


@dc.dataclass(slots=True)
class StagedWorkspace:
    """The staged copy, and what became of it once the block ended.

    Mutable, and deliberately so: ``removed`` is the one thing a caller
    cannot know from inside the block, because the removal happens as the
    block exits. Anything summarising the tree's fate has to read it
    afterwards or it will describe an intention rather than an outcome.

    Attributes
    ----------
    preparation : PublishPreparation
        Where the staged workspace lives.
    removed : bool | None
        Whether the tree was removed. :data:`None` while the block is open,
        and for a block that was asked to retain the tree, since no removal
        was attempted in either case.
    """

    preparation: PublishPreparation
    removed: bool | None = None

    @property
    def staging_root(self) -> Path:
        """Root of the copied workspace used by publication commands.

        Returns
        -------
        Path
            Root of the copied workspace used by publication commands.
        """
        return self.preparation.staging_root

    @property
    def retained(self) -> bool:
        """Whether the staged tree is still on disk.

        Read after the block ends. A removal that failed retains the tree
        just as surely as one that was never asked for, and a summary that
        told the two apart by intention rather than outcome would name a
        directory that is still there as gone.

        Returns
        -------
        bool
            Whether the tree outlived the block.
        """
        return self.removed is not True


def format_preparation_summary(
    preparation: PublishPreparation, *, retained: bool
) -> tuple[str, ...]:
    """Return formatted summary lines for staging results.

    ``retained`` says whether the staged tree outlives the publish. It is
    required rather than defaulted because the honest answer changed with
    issue #269: cleanup now defaults to on, so by the time a caller reads
    this the tree has usually gone, and a line reading ``Staged workspace
    at:`` alone names a path that no longer exists.

    Returns
    -------
    tuple of str
        The summary lines, the first naming the staged tree and its fate.
    """
    location = f"Staged workspace at: {preparation.staging_root}"
    if not retained:
        location = f"{location} (removed)"
    return (location, "Workspace READMEs are handled by lading bump.")
