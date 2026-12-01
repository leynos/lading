r"""Carry the secrets a digest-checked run hides, and hide them where output leaves.

:func:`use_secrets` opens a scope for a block of work and yields it as a
:class:`SecretScope`. That object is the explicit handle given to anything that
learns secrets mid-command, such as the redacting runner reading a command's
own Cargo home, so it can hide them as well. A command never reaches for an
enclosing scope: what a scope learned is handed back to the scope that encloses
it as the block ends, so a token one command revealed stays hidden from later
diagnostics until the outermost scope ends.

Command entry points choose when to install process-wide log protection.
The scope owns secret values and sanitizes exceptions leaving the block.
The enclosing scope inherits the values learned by a child.

Examples
--------
>>> with use_secrets(("abc",)) as scope:
...     scope.hide(("xyz",))
...     scope.redact("abc xyz")
'<redacted> <redacted>'
"""

import collections.abc as cabc
import contextlib
import contextvars
import itertools
import typing as typ

from lading.utils.exception_redaction import sanitize_exception
from lading.utils.redaction import ordered_secrets, redact_text


class SecretScope:
    """The secrets one block hides, which a command it is given may extend.

    Parameters
    ----------
    secrets : cabc.Iterable[str]
        The values known when the scope opens.
    parent : SecretScope | None
        The enclosing scope, whose secrets this one hides as well.

    Examples
    --------
    >>> scope = SecretScope(("abc",))
    >>> scope.hide(("xyz",))
    >>> scope.redact("abc xyz")
    '<redacted> <redacted>'
    """

    __slots__ = ("_own", "parent")

    def __init__(
        self, secrets: cabc.Iterable[str] = (), *, parent: SecretScope | None = None
    ) -> None:
        """Hold ``secrets`` beneath ``parent``."""
        self._own = ordered_secrets(secrets)
        self.parent = parent

    @property
    def own(self) -> tuple[str, ...]:
        """The values this scope was opened with or has learned since."""
        return self._own

    @property
    def secrets(self) -> tuple[str, ...]:
        """Every value hidden here: this scope's and each enclosing one's."""
        chain = itertools.chain.from_iterable(scope.own for scope in self._lineage())
        return ordered_secrets(chain)

    def _lineage(self) -> cabc.Iterator[SecretScope]:
        """Yield this scope, then each enclosing scope outwards."""
        scope: SecretScope | None = self
        while scope is not None:
            yield scope
            scope = scope.parent

    def hide(self, values: cabc.Iterable[str]) -> None:
        """Hide ``values`` too, for the rest of this scope.

        The tuple is replaced whole, so a concurrent reader sees either the
        old or the new set.
        """
        self._own = ordered_secrets((*self._own, *values))

    def promote(self) -> None:
        """Carry learned values into the enclosing scope."""
        if self.parent is not None:
            self.parent.hide(self.own)

    def redact(self, text: str) -> str:
        """Return ``text`` with every secret this scope hides replaced.

        Returns
        -------
        str
            ``text`` with each known value replaced by the marker.
        """
        return redact_text(text, self.secrets)


# The innermost open scope in this context.
_ACTIVE: contextvars.ContextVar[SecretScope | None] = contextvars.ContextVar(
    "lading_active_secrets", default=None
)


def _raise_replacement(safe: Exception) -> typ.Never:
    """Raise with the sanitized explicit cause."""
    raise safe from safe.__cause__


@contextlib.contextmanager
def use_secrets(secrets: cabc.Iterable[str] = ()) -> cabc.Generator[SecretScope]:
    """Track known values during the block and sanitize escaping exceptions.

    When the block ends, the scope hands the values it learned to the enclosing
    scope. A command that needs log protection installs it at its entry point.

    Yields
    ------
    SecretScope
        The explicit handle to give to a runner that may learn further values.
    """
    scope = SecretScope(secrets, parent=_ACTIVE.get())
    token = _ACTIVE.set(scope)
    try:
        yield scope
    except Exception as exc:
        safe = sanitize_exception(exc, scope.redact)
        if safe is exc:
            raise
        try:
            _raise_replacement(safe)
        except Exception:
            # Python sets the implicit context even with an explicit cause.
            # A bare re-raise preserves the cleared link.
            safe.__context__ = None
            raise
    finally:
        scope.promote()
        _ACTIVE.reset(token)
