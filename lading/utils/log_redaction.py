"""Redact log records while a digest-checked run is active.

This module is a deliberate, isolated exception to the rule that a library does
not touch global state. Hiding a credential from the logs is only guaranteed if
it happens wherever a record can be created or formatted, and a record can come
from any logger and be handled by a handler attached anywhere, so three hooks
are used, each switched on only while a digest-checked run holds secrets:

- a :class:`LogRedaction` wrapping the record factory, which redacts the
  message (arguments applied), traceback and stack text as the record is
  created;
- a wrapper around ``logging.Logger.makeRecord``, because
  ``extra`` fields are applied after the factory has run;
- a :class:`RedactingFilter` on the root logger's handlers (and on any handler
  :func:`protect_handler` is given later), as a further layer.

Command entry points acquire a protection handle through
:func:`protect_process_logging`. Overlapping runs share one installed hook.
The handle owns the active scopes and removes the hook when the last scope
leaves. The previous logging factory and method then take over again.
"""

import collections.abc as cabc
import contextlib
import logging
import threading
import typing as typ

from lading.utils.exception_redaction import Redact, scrub_value
from lading.utils.redaction import redact_text

if typ.TYPE_CHECKING:
    from lading.utils.secret_scope import SecretScope

_STANDARD_ATTRIBUTES = frozenset(logging.makeLogRecord({}).__dict__)
_STANDARD_METADATA = _STANDARD_ATTRIBUTES - {"msg", "exc_text", "stack_info"}


def redact_record(record: logging.LogRecord, redact: Redact) -> None:
    """Render ``record`` and redact its message, traceback and stack text.

    The arguments are applied and cleared, and the traceback is formatted now
    and cached as ``exc_text``, so whatever handler formats the record later sees
    only redacted text.
    """
    record.msg = redact(record.getMessage())
    record.args = ()
    if record.exc_info:
        if not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        # Some handlers render exc_info independently of cached exception text.
        record.exc_info = None
    if record.exc_text:
        record.exc_text = redact(record.exc_text)
    if record.stack_info:
        record.stack_info = redact(record.stack_info)
    _redact_metadata(record, redact)


def _redact_metadata(record: logging.LogRecord, redact: Redact) -> None:
    """Mask standard text fields without changing numeric logging metadata."""
    for name in _STANDARD_METADATA:
        value = getattr(record, name, None)
        if isinstance(value, str):
            setattr(record, name, redact(value))


def redact_extras(record: logging.LogRecord, redact: Redact) -> None:
    """Redact every ``extra`` field of ``record``, at any depth.

    ``Logger.makeRecord`` adds these after the record factory has run, so this
    runs on the complete record.
    """
    for name in set(vars(record)) - _STANDARD_ATTRIBUTES:
        setattr(record, name, scrub_value(getattr(record, name), redact))


class RedactingFilter(logging.Filter):
    """A handler filter that redacts every record it passes.

    Parameters
    ----------
    redact : Redact
        Replaces secrets in one string.
    """

    def __init__(self, redact: Redact) -> None:
        """Remember ``redact`` for every later record."""
        super().__init__("lading-redaction")
        self._redact = redact
        self._handlers: list[logging.Handler] = []

    def attach(self, handler: logging.Handler) -> None:
        """Install this filter on ``handler`` until :meth:`detach_all`."""
        handler.addFilter(self)
        self._handlers.append(handler)

    def detach_all(self) -> None:
        """Remove this filter from every handler it was attached to."""
        for handler in self._handlers:
            handler.removeFilter(self)
        self._handlers.clear()

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact ``record`` in place and let it through.

        Returns
        -------
        bool
            Always ``True``; the record is rewritten, never dropped.
        """
        redact_record(record, self._redact)
        redact_extras(record, self._redact)
        return True


class LogRedaction:
    """Own the three process-wide hooks while protected runs are active.

    The instance also serves as the installed record factory. The previous
    hooks are supplied by the entry point that first installs it.
    """

    def __init__(
        self,
        previous_factory: cabc.Callable[..., logging.LogRecord],
        previous_make_record: cabc.Callable[..., logging.LogRecord],
    ) -> None:
        """Capture the hooks to restore when protection ends."""
        self._previous_factory = previous_factory
        self._previous_make_record = previous_make_record
        self.handler_filter = RedactingFilter(self.redact)
        self._scopes: tuple[SecretScope, ...] = ()
        self._installed_make_record: cabc.Callable[..., logging.LogRecord] | None = None

    def redact(self, text: str) -> str:
        """Hide the union of active secrets, longest value first."""
        scopes = self._scopes
        return redact_text(
            text, tuple(value for scope in scopes for value in scope.secrets)
        )

    def __call__(self, *args: object, **kwargs: object) -> logging.LogRecord:
        """Create and redact a record before any handler receives it."""
        record = self._previous_factory(*args, **kwargs)
        if self._scopes:
            redact_record(record, self.redact)
        return record

    def make_record(
        self, logger: logging.Logger, *args: object, **kwargs: object
    ) -> logging.LogRecord:
        """Redact extras after the preceding method has attached them."""
        record = self._previous_make_record(logger, *args, **kwargs)
        if self._scopes:
            redact_extras(record, self.redact)
        return record

    def install(self) -> None:
        """Install this handle after its first scope has been registered."""
        for handler in logging.getLogger().handlers:
            self.handler_filter.attach(handler)
        logging.setLogRecordFactory(self)

        # Keep a real function on Logger so its descriptor binds the logger.
        def make_record(
            logger: logging.Logger, *args: object, **kwargs: object
        ) -> logging.LogRecord:
            """Delegate record creation to this protection handle."""
            return self.make_record(logger, *args, **kwargs)

        self._installed_make_record = make_record
        setattr(logging.Logger, "makeRecord", make_record)  # ruff: ignore[set-attr-with-constant] -- assignment changes the class method

    def register(self, scope: SecretScope) -> None:
        """Make a new invocation's secrets visible to the installed hooks."""
        self._scopes = (*self._scopes, scope)

    def release(self, scope: SecretScope) -> bool:
        """Hand off learned values and remove protection on the last release.

        Returns
        -------
        bool
            Whether at least one protected scope remains.
        """
        scope.promote()
        scopes = list(self._scopes)
        scopes.remove(scope)
        self._scopes = tuple(scopes)
        if self._scopes:
            return True
        if logging.getLogRecordFactory() is self:
            logging.setLogRecordFactory(self._previous_factory)
        if logging.Logger.makeRecord is self._installed_make_record:
            setattr(logging.Logger, "makeRecord", self._previous_make_record)  # ruff: ignore[set-attr-with-constant] -- restores the previous method
        self.handler_filter.detach_all()
        return False


class _ProcessLogging:
    """Coordinate the single temporary logging adapter for this process.

    Third-party loggers can wrap the factory or method while they are
    installed, so their current identities cannot identify our active handle.
    Only registration, handler attachment and restoration take this lock.
    """

    def __init__(self) -> None:
        """Start without a handle until the first checked scope opens."""
        self._lock = threading.Lock()
        self._active: LogRedaction | None = None

    def acquire(self, scope: SecretScope) -> LogRedaction:
        """Join the existing handle or install one for the first scope."""
        with self._lock:
            hooks = self._active
            if hooks is None:
                hooks = LogRedaction(
                    logging.getLogRecordFactory(), logging.Logger.makeRecord
                )
                hooks.register(scope)
                hooks.install()
                self._active = hooks
            else:
                hooks.register(scope)
            return hooks

    def release(self, hooks: LogRedaction, scope: SecretScope) -> None:
        """Restore the process hooks when their final scope ends."""
        with self._lock:
            if not hooks.release(scope):
                self._active = None

    def attach(self, handler: logging.Handler) -> None:
        """Protect a handler being added during an active scope."""
        with self._lock:
            if self._active is not None:
                self._active.handler_filter.attach(handler)


_PROCESS_LOGGING = _ProcessLogging()


@contextlib.contextmanager
def protect_process_logging(
    scope: SecretScope | None,
) -> cabc.Generator[LogRedaction | None]:
    """Register the scope for the duration of a command.

    A plain invocation supplies no scope. The lock protects transitions
    between runs and is released before command execution and log emission.

    Yields
    ------
    LogRedaction | None
        The installed protection handle, or ``None`` for a plain invocation.
    """
    if scope is None:
        yield None
        return
    hooks = _PROCESS_LOGGING.acquire(scope)
    try:
        yield hooks
    finally:
        _PROCESS_LOGGING.release(hooks, scope)


def protect_handler(handler: logging.Handler) -> None:
    """Protect a root handler added after the command entry point starts."""
    _PROCESS_LOGGING.attach(handler)
