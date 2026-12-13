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

Examples
--------
>>> import io
>>> facade = EchoFacade(io.StringIO(), "stdout")
>>> facade.write("hello")
5
>>> facade.close()
"""

import typing as typ

from lading.utils.redaction import SecretRedactor

from .stream_relay import TextSink, write_to_relay_sink

if typ.TYPE_CHECKING:
    from .relay_events import StreamName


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
    """

    def __init__(
        self,
        sink: TextSink | None,
        stream: StreamName,
        secrets: tuple[str, ...] = (),
    ) -> None:
        """Remember the parent stream and start with nothing held back."""
        self._sink = sink
        self._binary_sink: typ.BinaryIO | None = None
        self._stream = stream
        self._redactor = SecretRedactor(secrets) if secrets else None

    def write(self, payload: str, /) -> int:
        """Mirror ``payload`` and report the characters cuprum handed over.

        Returns
        -------
        int
            ``len(payload)``, which cuprum ignores; returning it keeps the
            sink conforming to the text-stream protocol.
        """
        redactor = self._redactor
        shown = payload if redactor is None else redactor.feed(payload)
        self._sink, self._binary_sink = write_to_relay_sink(
            self._sink, self._binary_sink, self._stream, shown
        )
        return len(payload)

    def flush(self, /) -> None:
        """Accept cuprum's per-chunk flush.

        :func:`write_to_relay_sink` already flushes the parent stream after
        every payload. Flushing a held-back redaction tail here would reveal
        the prefix of a secret split across two chunks, so the real tail flush
        happens in :meth:`close`.
        """

    def close(self) -> None:
        """Emit the redactor's held-back tail once the stream has ended."""
        if self._redactor is None:
            return
        self._sink, self._binary_sink = write_to_relay_sink(
            self._sink, self._binary_sink, self._stream, self._redactor.flush()
        )


__all__ = ["EchoFacade"]
