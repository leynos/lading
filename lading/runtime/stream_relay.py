"""Mirror decoded subprocess output through text or binary parent streams.

The helpers keep subprocess capture independent of output mirroring when a
parent text stream cannot encode decoded UTF-8. Relay callers retain the sink
state returned by :func:`write_to_relay_sink` for each successive output chunk,
which preserves normal text writes until a Unicode encoding failure selects the
parent stream's UTF-8 binary buffer.

Typical use is to derive deterministic thread names with
:func:`format_thread_name`, then pass the active text and binary sinks through
:func:`write_to_relay_sink` while relaying a subprocess stream.
"""

import codecs
import dataclasses as dc
import logging
import re
import typing as typ
from pathlib import Path

from lading.utils.redaction import SecretRedactor

from .relay_events import StreamName, emit_relay_event

_THREAD_NAME_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")
_LOGGER = logging.getLogger(__name__)
_STREAM_CHUNK_SIZE = 4096


class TextSink(typ.Protocol):
    """A writable text stream the relay can mirror output into.

    ``typing.TextIO`` names the concrete ``io.TextIOWrapper`` in typeshed and
    is nominal, so a sink that wraps a binary buffer itself -- a logging
    stream, a test double, a captured pipe -- is not assignable to it even
    though the relay only calls ``write`` and ``flush``. The relay is also
    stated to fall back to ``sink.buffer``, so the stream it accepts cannot be
    limited to the concrete wrapper anyway.

    The optional binary ``buffer`` is deliberately absent from this protocol.
    Declaring it would require every conforming stream to expose one, and the
    relay already discovers it dynamically in :func:`_write_to_text_sink`;
    that lookup is what makes a text-only sink degrade to disabled mirroring
    rather than fail.
    """

    def write(self, payload: str, /) -> int:
        """Write text and return the number of characters written."""
        ...

    def flush(self, /) -> None:
        """Flush any pending output."""
        ...


def format_thread_name(program: str, stream: StreamName) -> str:
    """Return a deterministic, filesystem-safe relay thread name.

    Parameters
    ----------
    program : str
        Program path or name associated with the subprocess stream.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the child stream.

    Returns
    -------
    str
        A ``lading-cmd-`` prefixed name using the program basename and stream
        label, with other characters replaced by hyphens.

    Examples
    --------
    >>> format_thread_name("C:/Tools/cargo.exe", "stdout")
    'lading-cmd-cargo.exe-stdout'
    """
    base = Path(program).name or program
    safe = _THREAD_NAME_PATTERN.sub("-", base).strip("-") or "command"
    return f"lading-cmd-{safe}-{stream}"


def write_to_relay_sink(
    sink: TextSink | None,
    binary_sink: typ.BinaryIO | None,
    stream: StreamName,
    payload: str,
) -> tuple[TextSink | None, typ.BinaryIO | None]:
    """Mirror one decoded relay payload and return the next sink state.

    Parameters
    ----------
    sink : TextSink | None
        Active parent text stream, or :data:`None` when mirroring is disabled.
    binary_sink : typ.BinaryIO | None
        Active parent binary stream after an earlier encoding fallback, or
        :data:`None` while text mirroring remains active.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the relayed child stream.
    payload : str
        Decoded UTF-8 text to mirror.

    Returns
    -------
    tuple[TextSink | None, typ.BinaryIO | None]
        The active text stream and persistent binary stream for the next relay
        payload. A Unicode encoding failure selects ``sink.buffer`` and writes
        this and later payloads as exact UTF-8 bytes. A text-only sink returns
        ``(None, None)`` to disable mirroring without affecting capture.

    Examples
    --------
    >>> import io
    >>> sink = io.StringIO()
    >>> active_sink, binary_sink = write_to_relay_sink(
    ...     sink, None, "stdout", "hello"
    ... )
    >>> active_sink is sink and binary_sink is None
    True
    """
    if sink is None or not payload:
        return sink, binary_sink
    if binary_sink is not None:
        return _write_to_binary_sink(sink, binary_sink, stream, payload)
    return _write_to_text_sink(sink, stream, payload)


def _write_to_binary_sink(
    sink: TextSink,
    binary_sink: typ.BinaryIO,
    stream: StreamName,
    payload: str,
) -> tuple[TextSink | None, typ.BinaryIO | None]:
    """Write a relay payload through an already-selected binary buffer."""
    try:
        binary_sink.write(payload.encode("utf-8"))
        binary_sink.flush()
    except BrokenPipeError:
        emit_relay_event("relay_mirror", stream, "disable_mirroring", "broken_pipe")
        return None, None
    return sink, binary_sink


def _write_to_text_sink(
    sink: TextSink,
    stream: StreamName,
    payload: str,
) -> tuple[TextSink | None, typ.BinaryIO | None]:
    """Write text and select the binary buffer after an encoding failure."""
    try:
        sink.write(payload)
        sink.flush()
    except BrokenPipeError:
        emit_relay_event("relay_mirror", stream, "disable_mirroring", "broken_pipe")
        return None, None
    except UnicodeEncodeError:
        selected_binary_sink = typ.cast(
            "typ.BinaryIO | None", getattr(sink, "buffer", None)
        )
        if selected_binary_sink is None:
            emit_relay_event(
                "relay_mirror", stream, "disable_mirroring", "unicode_encode"
            )
            return None, None
        try:
            sink.flush()
        except BrokenPipeError:
            emit_relay_event("relay_mirror", stream, "disable_mirroring", "broken_pipe")
            return None, None
        emit_relay_event("relay_mirror", stream, "text_to_binary", "unicode_encode")
        return _write_to_binary_sink(sink, selected_binary_sink, stream, payload)
    return sink, None


@dc.dataclass(frozen=True, slots=True)
class RelayCapture:
    """Where a relayed stream's text is captured, and what is hidden from view.

    Attributes
    ----------
    buffer : list[str]
        Receives every decoded chunk exactly as the child wrote it. Callers
        parse this, so it is never redacted.
    stream : StreamName
        ``"stdout"`` or ``"stderr"`` label for the relayed child stream.
    secrets : tuple[str, ...]
        Exact values to replace in the *mirrored* text only.
    max_chars : int | None
        Maximum characters appended to ``buffer``, or :data:`None` for no
        limit. The mirror is never truncated, and the source is still read to
        its end so a chatty child cannot block on a full pipe.
    """

    buffer: list[str]
    stream: StreamName
    secrets: tuple[str, ...] = ()
    max_chars: int | None = None


@dc.dataclass(slots=True)
class _CaptureBudget:
    """Append decoded text to a capture buffer while a character budget remains."""

    buffer: list[str]
    max_chars: int | None = None
    captured: int = 0

    def add(self, text: str) -> None:
        """Append as much of ``text`` as still fits, never exceeding the cap."""
        if self.max_chars is None:
            self.buffer.append(text)
            self.captured += len(text)
            return
        remaining = self.max_chars - self.captured
        if remaining <= 0:
            return
        kept = text if len(text) <= remaining else text[:remaining]
        self.buffer.append(kept)
        self.captured += len(kept)


def _shown(redactor: SecretRedactor | None, text: str, *, final: bool = False) -> str:
    """Return the part of ``text`` safe to mirror, flushing the tail when ``final``."""
    if redactor is None:
        return text
    return redactor.feed(text) + (redactor.flush() if final else "")


def relay_decoded(
    source: typ.IO[bytes] | None, sink: TextSink | None, capture: RelayCapture
) -> None:
    """Forward ``source`` into ``sink`` while capturing it unchanged.

    Captured text is raw; only the mirrored text has ``capture.secrets``
    replaced, so lading can parse what it captured and still never show a
    credential.

    Raises
    ------
    OSError
        If reading or closing the source stream fails.
    ValueError
        If a stream operation occurs on a closed stream.
    """  # ruff: ignore[docstring-extraneous-exception] -- raised by _relay_open
    if source is not None:
        _relay_open(source, sink, capture)


def _relay_open(
    source: typ.IO[bytes], sink: TextSink | None, capture: RelayCapture
) -> None:
    """Relay one open stream; see :func:`relay_decoded`."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    redactor = SecretRedactor(capture.secrets) if capture.secrets else None
    budget = _CaptureBudget(capture.buffer, capture.max_chars)
    active_sink = sink
    binary_sink: typ.BinaryIO | None = None
    try:
        try:
            while chunk := source.read(_STREAM_CHUNK_SIZE):
                text = decoder.decode(chunk)
                if text:
                    budget.add(text)
                active_sink, binary_sink = write_to_relay_sink(
                    active_sink, binary_sink, capture.stream, _shown(redactor, text)
                )
            tail = decoder.decode(b"", final=True)
            if tail:
                budget.add(tail)
            active_sink, binary_sink = write_to_relay_sink(
                active_sink,
                binary_sink,
                capture.stream,
                _shown(redactor, tail, final=True),
            )
        finally:
            source.close()
    except OSError, ValueError:  # pragma: no cover - defensive logging guard
        # Log first, then re-raise into threading.excepthook; join() may still
        # leave a partial buffer, which is preferable to hiding stream corruption.
        _LOGGER.exception("Stream relay thread failed")
        raise
