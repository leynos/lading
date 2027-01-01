"""What a digest run does, and how its refusals name it.

A run either records archive digests or checks archives against them. The
policy modules take a :class:`DigestMode`; the option spelling that a refusal
shows to the user is kept here, in one place.
"""

import enum


class DigestMode(enum.Enum):
    """Whether a run writes digests or compares against them."""

    CHECKING = "--expect-digests"
    RECORDING = "--record-digests"

    @property
    def flag(self) -> str:
        """The command-line option that selects this mode."""
        return self.value
