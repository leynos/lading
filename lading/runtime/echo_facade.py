"""Mirror cuprum's decoded child output through lading's relay policy.

Cuprum writes each decoded chunk of a child's output to a *sink* object that
needs only ``write(str)`` and ``flush()``. Lading's policy is narrower than
that: a payload its parent stream cannot encode falls back to that stream's
UTF-8 binary buffer for the rest of the stream, a closed reader disables
mirroring without touching capture, and each of those decisions emits an
ADR-007 event. All of that lives in
:func:`lading.runtime.stream_relay.write_to_relay_sink`, so the sink cuprum
receives here is a thin adapter over it rather than a reimplementation.

The facade deliberately exposes no ``buffer`` attribute. Cuprum prefers a sink
attribute named ``buffer`` over the text path and writes raw bytes to it, which
would bypass the helper and lose both the encoding-fallback decision and its
event; only the helper may reach the underlying sink's binary buffer.

Redaction is applied to the mirrored text and never to the captured text: a
caller parses what it captured, so a secret that happens to coincide with, say,
``cargo metadata`` JSON must survive there. A
:class:`~lading.utils.redaction.SecretRedactor` holds back a tail that could
begin a longer match, so :meth:`EchoFacade.close` flushes it once cuprum has
finished with the stream.

When a caller bounds capture with ``max_capture_chars``, the facade is also
where that bound is *enforced during the drain*. Cuprum captures a full stream
in memory when asked to, so a bounded capture chosen there would keep every byte
of a chatty child. The adapter therefore turns cuprum capture off for a capped
invocation and asks the facade to accumulate the head up to the cap as the text
arrives: the retained text is bounded while the run proceeds, the fail-closed
provenance check still reads the head, and the child is still drained to
completion so it cannot block on a full pipe.

Examples
--------
>>> import io
>>> facade = EchoFacade(io.StringIO(), "stdout")
>>> facade.write("hello")
5
>>> facade.close()
"""

import threading
import typing as typ

from lading.utils.redaction import SecretRedactor

from .stream_relay import TextSink, write_to_relay_sink

if typ.TYPE_CHECKING:
    from .relay_events import StreamName

#: Grace to let the final redaction-tail write finish before its blocked writer
#: is abandoned as a daemon thread, mirroring the grace cuprum's bounded
#: delivery worker uses. The tail is a handful of characters, so a responsive
#: console consumes it almost instantly; a stalled one is abandoned rather than
#: allowed to block the caller after the run has already finished.
_TAIL_DRAIN_GRACE_SECONDS: typ.Final[float] = 1.0


class EchoFacade:
    """A cuprum echo sink that preserves lading's text-first relay policy.

    Parameters
    ----------
    sink : TextSink | None
        The parent stream to mirror into, or :data:`None` to mirror nothing.
        A silenced stream still gets a facade so cuprum never falls back to the
        process's own ``sys.stdout`` or ``sys.stderr``.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the relayed child stream.
    secrets : tuple[str, ...]
        Exact values to replace in the *mirrored* text only.
    max_capture_chars : int | None
        Maximum characters of the child's decoded text the facade retains, from
        the head, or :data:`None` to retain everything. The cap is enforced as
        the text arrives, so a chatty child cannot grow the retained text past
        it even though its pipe is still drained.
    """

    def __init__(
        self,
        sink: TextSink | None,
        stream: StreamName,
        secrets: tuple[str, ...] = (),
        max_capture_chars: int | None = None,
    ) -> None:
        """Remember the parent stream and start with nothing held back."""
        self._sink = sink
        self._binary_sink: typ.BinaryIO | None = None
        self._stream = stream
        self._redactor = SecretRedactor(secrets) if secrets else None
        self._max_capture_chars = max_capture_chars
        self._captured: list[str] = []
        self._captured_chars = 0

    @property
    def captured(self) -> str:
        """The retained head of the child's decoded text.

        Returns
        -------
        str
            Every character the child wrote, or its first
            ``max_capture_chars`` characters when that bound is set.
        """
        return "".join(self._captured)

    def write(self, payload: str, /) -> int:
        """Mirror ``payload`` and report the characters cuprum handed over.

        Returns
        -------
        int
            ``len(payload)``, which cuprum ignores; returning it keeps the
            sink conforming to the text-stream protocol.
        """
        self._retain(payload)
        redactor = self._redactor
        shown = payload if redactor is None else redactor.feed(payload)
        self._sink, self._binary_sink = write_to_relay_sink(
            self._sink, self._binary_sink, self._stream, shown
        )
        return len(payload)

    def _retain(self, payload: str) -> None:
        """Append as much of ``payload`` as still fits the capture bound."""
        cap = self._max_capture_chars
        if cap is None:
            self._captured.append(payload)
            self._captured_chars += len(payload)
            return
        remaining = cap - self._captured_chars
        if remaining <= 0:
            return
        kept = payload if len(payload) <= remaining else payload[:remaining]
        self._captured.append(kept)
        self._captured_chars += len(kept)

    def flush(self, /) -> None:
        """Accept cuprum's per-chunk flush.

        :func:`write_to_relay_sink` already flushes the parent stream after
        every payload. Flushing a held-back redaction tail here would reveal
        the prefix of a secret split across two chunks, so the real tail flush
        happens in :meth:`close`.
        """

    def close(self) -> None:
        """Emit the redactor's held-back tail once the stream has ended.

        Cuprum has already torn down its delivery worker by the time this runs,
        so the tail write is bounded here instead: it runs on a daemon thread
        and is abandoned after :data:`_TAIL_DRAIN_GRACE_SECONDS` if the console
        is stalled. That keeps a blocked reader from holding the caller after
        the child has already finished, which is what a synchronous tail write
        would do.
        """
        if self._redactor is None:
            return
        tail = self._redactor.flush()
        if not tail:
            return
        writer = threading.Thread(target=self._write_tail, args=(tail,), daemon=True)
        writer.start()
        writer.join(timeout=_TAIL_DRAIN_GRACE_SECONDS)

    def _write_tail(self, tail: str) -> None:
        """Mirror the final redaction tail to the parent stream."""
        self._sink, self._binary_sink = write_to_relay_sink(
            self._sink, self._binary_sink, self._stream, tail
        )


__all__ = ["EchoFacade"]
