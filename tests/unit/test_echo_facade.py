"""Tests for the cuprum echo facade and the adapter's authorization boundary.

The facade is lading's answer to a cuprum sink: it exposes only ``write`` and
``flush`` (never a ``buffer`` attribute), delegates every mirroring decision to
:func:`lading.runtime.stream_relay.write_to_relay_sink`, and applies redaction
to the mirror alone. The authorization tests pin the one place R3 can be
defeated without the adapter code changing -- a scope that binds the program it
is about to run.
"""

import io
import typing as typ

import pytest
from cuprum import Program

from lading.runtime import (
    CaptureControls,
    CommandPreparationError,
    subprocess_runner,
)
from lading.runtime.echo_facade import EchoFacade
from lading.utils.redaction import REDACTED


def test_facade_exposes_no_buffer_attribute() -> None:
    """Cuprum writes raw bytes to a sink's ``buffer``; the facade must not offer one."""
    facade = EchoFacade(io.StringIO(), "stdout")

    assert not hasattr(facade, "buffer"), (
        "a facade exposing .buffer would make cuprum bypass the relay helper"
    )


def test_facade_mirrors_text_and_reports_length() -> None:
    """``write`` forwards the payload and returns the character count."""
    sink = io.StringIO()
    facade = EchoFacade(sink, "stdout")

    written = facade.write("hello")

    assert written == 5, "write must report the characters cuprum handed over"
    assert sink.getvalue() == "hello", "the payload must reach the parent stream"


def test_facade_silences_a_disabled_stream() -> None:
    """A ``None`` sink mirrors nothing and never raises."""
    facade = EchoFacade(None, "stdout")

    assert facade.write("payload") == 7, "a silenced stream still reports a length"
    facade.flush()
    facade.close()


def test_facade_redacts_the_mirror_and_holds_a_split_secret() -> None:
    """A secret split across two chunks is hidden from the mirror."""
    sink = io.StringIO()
    facade = EchoFacade(sink, "stdout", secrets=("hunter2",))

    facade.write("token hun")
    facade.write("ter2 done")
    facade.close()

    assert REDACTED in sink.getvalue(), "the mirrored secret must be redacted"
    assert "hunter2" not in sink.getvalue(), "no fragment may show the secret"


def test_facade_flush_does_not_reveal_a_held_back_tail() -> None:
    """A per-chunk flush must not emit the raw tail a redactor holds back."""
    sink = io.StringIO()
    facade = EchoFacade(sink, "stdout", secrets=("hunter2",))

    facade.write("token hun")
    facade.flush()

    assert "hun" not in sink.getvalue(), (
        "flush must not reveal the prefix of a secret split across chunks"
    )


def test_binding_refusal_is_a_preparation_error() -> None:
    """An enclosing binding of the program is refused as a preparation failure.

    A bound program would run a file the allowlist never authorized, so the
    adapter refuses before spawning. The error must be a preparation error, not
    a spawn error, so a caller does not report it as a missing binary.
    """
    from cuprum import bind_executable, scoped

    from lading.utils.commands import catalogue_for

    program = Program("echo")
    catalogue = catalogue_for(program)
    with (
        scoped(catalogue=catalogue),
        bind_executable(program, "/bin/true"),
        pytest.raises(CommandPreparationError) as excinfo,
    ):
        subprocess_runner(["echo", "hi"], controls=CaptureControls(echo_stdout=False))

    assert excinfo.value.program == "echo", "the error must name the program"
    assert "bound" in str(excinfo.value), "the error must explain the binding"


def test_unknown_program_is_a_preparation_error_not_a_spawn_error() -> None:
    """A catalogue rejection is reported as a preparation failure."""
    # A program the shared catalogue does not name is added per invocation, so
    # the only rejection the adapter can provoke with a bare name is a scope
    # denial. That is still a preparation error, covered above; this test pins
    # the class relationship that the mapping relies on.
    from cuprum import ForbiddenProgramError

    assert issubclass(ForbiddenProgramError, PermissionError), (
        "a forbidden program subclasses PermissionError, so the adapter must "
        "catch it before the OSError spawn clause"
    )


def test_missing_program_is_a_spawn_error_with_the_oserror_chained() -> None:
    """An absent executable is a spawn failure, not a preparation failure."""
    from lading.runtime import CommandSpawnError

    with pytest.raises(CommandSpawnError) as excinfo:
        subprocess_runner(["/nonexistent/tool-xyz"])

    assert isinstance(excinfo.value.__cause__, FileNotFoundError), (
        "the launch OSError must stay chained"
    )


def test_catalogue_rejection_would_be_a_preparation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``sh.make`` rejecting a program becomes a preparation error, not a spawn one."""
    import importlib

    import cuprum

    adapter = importlib.import_module("lading.runtime.subprocess_runner")

    def _reject(*_args: object, **_kwargs: object) -> typ.NoReturn:
        """Raise the catalogue error ``sh.make`` raises for an unknown program."""
        message = "blocked"
        raise cuprum.UnknownProgramError(message)

    monkeypatch.setattr(adapter.sh, "make", _reject)

    with pytest.raises(CommandPreparationError) as excinfo:
        subprocess_runner(["git", "status"])

    assert isinstance(excinfo.value.reason, cuprum.UnknownProgramError), (
        "the catalogue error must be retained as the reason"
    )


def test_forbidden_program_is_a_preparation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A scope denial surfaces as a preparation error, not a spawn error.

    ``ForbiddenProgramError`` subclasses ``PermissionError``, so a later
    ``OSError`` clause would catch it if the preparation clause were removed.
    Injecting it at the command-construction boundary proves the adapter's
    clause ordering, which the inheritance assertion alone cannot.
    """
    import importlib

    import cuprum

    adapter = importlib.import_module("lading.runtime.subprocess_runner")

    def _forbid(*_args: object, **_kwargs: object) -> typ.NoReturn:
        """Raise the scope denial cuprum raises for a forbidden program."""
        denied = cuprum.Program("git")
        raise cuprum.ForbiddenProgramError(denied, restricted_state=True)

    monkeypatch.setattr(adapter.sh, "make", _forbid)

    with pytest.raises(CommandPreparationError) as excinfo:
        subprocess_runner(["git", "status"])

    assert isinstance(excinfo.value.reason, cuprum.ForbiddenProgramError), (
        "a scope denial must be retained as the reason, not treated as a spawn "
        "failure that a caller would report as a missing binary"
    )


def test_facade_enforces_the_capture_cap_while_draining() -> None:
    """The head is retained only up to the cap, so a chatty child is bounded."""
    facade = EchoFacade(io.StringIO(), "stdout", max_capture_chars=4)

    for _ in range(1000):
        facade.write("x" * 100)

    assert facade.captured == "x" * 4, (
        "the facade must retain only the capped head, not the whole stream"
    )


def test_facade_without_a_cap_retains_everything() -> None:
    """An uncapped facade keeps the complete stream."""
    facade = EchoFacade(io.StringIO(), "stdout")

    facade.write("abc")
    facade.write("def")

    assert facade.captured == "abcdef", "an uncapped facade retains the whole stream"
