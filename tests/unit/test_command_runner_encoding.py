"""Regression tests for the adapter's output encoding boundaries.

The adapter now hands cuprum an :class:`~lading.runtime.echo_facade.EchoFacade`
that delegates every mirroring decision to
:func:`lading.runtime.stream_relay.write_to_relay_sink`. These tests pin the
two things that delegation has to preserve: a payload the parent stream cannot
encode falls back to that stream's UTF-8 binary buffer for the rest of the
stream, and capture stays raw whatever the mirror does.
"""

import sys
import typing as typ
from importlib import import_module

from hypothesis import given
from hypothesis import strategies as st

from lading.runtime.echo_facade import EchoFacade
from lading.runtime.subprocess_runner import write_to_sink
from tests.helpers.relay_sinks import _Cp1252Sink, _TextOnlyCp1252Sink

if typ.TYPE_CHECKING:
    import pytest

subprocess_runner_module = import_module("lading.runtime.subprocess_runner")

_UNICODE_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",)), max_size=64
)


def _mirror_through_facade(sink: _Cp1252Sink, payload: str) -> None:
    """Mirror ``payload`` through a facade wrapping ``sink`` and close it."""
    facade = EchoFacade(sink, "stdout")
    facade.write(payload)
    facade.close()


class TestSubprocessRunnerEncoding:
    """Regression coverage for the adapter's relay encoding boundaries."""

    def test_write_to_sink_falls_back_to_utf8_bytes(self) -> None:
        """Unicode rejected by a text sink should reach its binary buffer intact."""
        payload = "Cargo metadata: ś ń\n"
        sink = _Cp1252Sink()

        result = write_to_sink(sink, payload, "stdout")

        assert result is sink, "encoding fallback should preserve the original sink"
        assert sink.flush_count == 1, "text sink should flush before binary fallback"
        assert sink.buffer.getvalue() == payload.encode("utf-8"), (
            "fallback should write exact UTF-8 bytes"
        )
        assert sink.buffer.is_flushed, "binary fallback should flush its buffer"
        assert sink.events == [
            "text_write",
            "text_flush",
            "binary_write",
            "binary_flush",
        ], "fallback should flush text before binary output"

    def test_write_to_sink_disables_text_only_sink_after_encoding_error(self) -> None:
        """An encoding-rejecting sink without a buffer should be disabled."""
        assert (
            write_to_sink(_TextOnlyCp1252Sink(), "Cargo metadata: ś ń\n", "stdout")
            is None
        ), "text-only sink should disable mirroring"

    def test_facade_mirrors_unicode_through_binary_fallback(self) -> None:
        """The facade reaches the binary buffer when text encoding fails."""
        payload = "Cargo metadata: ś ń\n"
        sink = _Cp1252Sink()

        _mirror_through_facade(sink, payload)

        assert sink.buffer.getvalue() == payload.encode("utf-8"), (
            "the facade should mirror exact UTF-8 bytes after the fallback"
        )

    def test_facade_keeps_binary_mode_after_encoding_fallback(self) -> None:
        """A chunk after the fallback bypasses the text sink entirely."""
        sink = _Cp1252Sink()
        facade = EchoFacade(sink, "stdout")

        # ``ś`` is outside CP1252, so this chunk selects the binary fallback.
        facade.write("ś\n")
        event_count = len(sink.events)
        facade.write("more\n")
        facade.close()

        # The next chunk must not attempt another text write: the fallback is
        # sticky for the rest of the stream.
        assert sink.events[event_count:] == ["binary_write", "binary_flush"], (
            "chunks after fallback should remain UTF-8 rather than return to CP1252"
        )

    def test_facade_disables_a_text_only_sink_and_keeps_writing(self) -> None:
        """A text-only sink is disabled without raising into the adapter."""
        facade = EchoFacade(_TextOnlyCp1252Sink(), "stdout")

        assert facade.write("ś\n") == 2, "write reports the characters handed over"
        facade.write("more\n")
        facade.close()

    def test_invoke_via_subprocess_preserves_unicode_with_narrow_stdout(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A real child process should retain UTF-8 output after stream fallback."""
        payload = "Cargo metadata: ś ń\n"
        child_script = (
            f"import sys; sys.stdout.buffer.write({payload.encode('utf-8')!r})"
        )
        sink = _Cp1252Sink()
        monkeypatch.setattr(subprocess_runner_module.sys, "stdout", sink)

        exit_code, stdout, stderr = subprocess_runner_module.invoke_via_subprocess(
            sys.executable,
            ("-c", child_script),
            subprocess_runner_module.CommandContext(),
        )

        assert exit_code == 0, "child process should exit successfully"
        assert stdout == payload, "subprocess boundary should return complete stdout"
        assert not stderr, "child process should not emit stderr"
        assert sink.buffer.getvalue() == payload.encode("utf-8"), (
            "subprocess relay should mirror exact UTF-8 bytes"
        )

    @given(payload=_UNICODE_TEXT)
    def test_write_to_sink_preserves_arbitrary_unicode_in_binary_fallback(
        self,
        payload: str,
    ) -> None:
        """Any payload containing a CP1252 gap should reach the binary buffer intact."""
        unicode_payload = f"{payload}ś"
        sink = _Cp1252Sink()

        result = write_to_sink(sink, unicode_payload, "stdout")

        assert result is sink, "binary fallback should preserve the sink"
        assert sink.buffer.getvalue() == unicode_payload.encode("utf-8"), (
            "binary fallback should preserve arbitrary Unicode bytes"
        )

    @given(payload=_UNICODE_TEXT)
    def test_facade_preserves_arbitrary_unicode_across_binary_transition(
        self,
        payload: str,
    ) -> None:
        """The facade mirrors arbitrary Unicode exactly across the transition."""
        initial = "initial é\n"
        remainder = f"{payload}ślater é\n"
        sink = _Cp1252Sink()
        facade = EchoFacade(sink, "stdout")

        facade.write(initial)
        facade.write(remainder)
        facade.close()

        # The first chunk is CP1252-encodable and stays text; from the fallback
        # onward the bytes are exact UTF-8.
        expected = initial.encode("cp1252") + remainder.encode("utf-8")
        assert sink.buffer.getvalue() == expected, (
            "the binary buffer must hold the post-transition payload as UTF-8"
        )
