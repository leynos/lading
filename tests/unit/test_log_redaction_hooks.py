"""Log hooks redact records at creation, and are restored when scopes end."""

import collections.abc as cabc
import contextlib
import logging
import threading
import typing as typ
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from rich.logging import RichHandler

from lading import config as config_module
from lading.commands import publish
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_errors import ExpectedDigestsError
from lading.utils.log_redaction import protect_process_logging
from lading.utils.redaction import REDACTED, redact_text
from lading.utils.secret_scope import use_secrets
from tests.helpers.publish_digests import PublishRig

_LEAK = "exc-credential-44dd55ee66ff"


@contextlib.contextmanager
def _logged_scope(secrets: cabc.Iterable[str]) -> cabc.Generator[None]:
    """Use the same explicit logging boundary as a checked command."""
    with use_secrets(secrets) as scope, protect_process_logging(scope):
        yield


def _redact(text: str) -> str:
    """Replace the synthetic token in ``text``."""
    return redact_text(text, (_LEAK,))


def test_start_log_and_validation_run_inside_the_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A token in the workspace path is hidden from the very first log line."""
    caplog.set_level(logging.INFO)
    rig = PublishRig.create(tmp_path / _LEAK)

    rig.run(
        monkeypatch,
        expect_digests=rig.digests_file(),
        environment=CargoEnvironment(None, None, (_LEAK,)),
    )

    assert "Starting publish workflow" in caplog.text, "the start log must appear"
    assert _LEAK not in caplog.text, "no record may show the token in the path"


def test_handler_on_a_specific_logger_receives_only_redacted_records(
    tmp_path: Path,
) -> None:
    """Redaction happens at record creation, so any handler is covered."""
    seen: list[str] = []

    class _Collect(logging.Handler):
        """Collect formatted records."""

        def emit(self, record: logging.LogRecord) -> None:
            """Remember the rendered record, traceback included."""
            seen.append(self.format(record))

    handler = _Collect()
    target = logging.getLogger("lading.commands.publish")
    previous_level = target.level
    target.setLevel(logging.INFO)
    target.addHandler(handler)
    rig = PublishRig.create(tmp_path / _LEAK)
    options = publish.PublishOptions(
        build_directory=rig.build_directory,
        command_runner=rig.cargo,
        expect_digests=rig.digests_file({"alpha": b"x"}),
        cargo_environment=CargoEnvironment(None, None, (_LEAK,)),
    )
    try:
        with pytest.raises(ExpectedDigestsError):
            publish.run(
                rig.root, config_module.LadingConfig(), rig.workspace(), options=options
            )
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)

    assert any("Starting publish workflow" in line for line in seen), (
        "the direct handler must receive the start log"
    )
    assert _LEAK not in "\n".join(seen), "and it must not show the token"


def test_extra_fields_are_redacted_for_a_handler_on_a_specific_logger() -> None:
    """``extra`` is applied after the record factory, and is covered too."""
    seen: list[str] = []

    class _Note(logging.Handler):
        """Render a formatter that reads the ``extra`` fields."""

        def emit(self, record: logging.LogRecord) -> None:
            """Remember the rendered record."""
            seen.append(self.format(record))

    handler = _Note()
    handler.setFormatter(logging.Formatter("%(message)s | %(note)s | %(nested)s"))
    target = logging.getLogger("lading.commands.publish")
    previous_level = target.level
    target.setLevel(logging.INFO)
    target.addHandler(handler)
    try:
        with _logged_scope((_LEAK,)):
            target.info(
                "event",
                extra={"note": f"token {_LEAK}", "nested": {"k": [f"v {_LEAK}"]}},
            )
        target.info("after", extra={"note": _LEAK, "nested": "x"})
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)

    assert _LEAK not in seen[0], "no extra field may show the token inside the scope"
    assert REDACTED in seen[0], "the redaction must show"
    assert _LEAK in seen[1], "outside the scope nothing is altered"
    assert logging.Logger.makeRecord.__name__ == "makeRecord", (
        "the original makeRecord must be restored"
    )


def test_nested_scopes_hide_a_longer_token_whole() -> None:
    """An outer secret that prefixes an inner one must not split it.

    The installed handle must hide the complete value using both scopes.
    Replacing the outer value first would leave the inner value's suffix.
    """
    short = "token-0123456789abcdef"
    long = f"{short}9876543210"
    seen: list[str] = []

    class _Show(logging.Handler):
        """Render the message and the ``note`` extra."""

        def emit(self, record: logging.LogRecord) -> None:
            """Remember the rendered record."""
            seen.append(self.format(record))

    handler = _Show()
    handler.setFormatter(logging.Formatter("%(message)s | %(note)s"))
    target = logging.getLogger("lading.commands.publish")
    previous_level = target.level
    target.setLevel(logging.INFO)
    target.addHandler(handler)
    try:
        with _logged_scope((short,)), _logged_scope((long,)):
            target.info("token %s", long, extra={"note": [f"also {long}"]})
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)

    assert "9876543210" not in seen[0], "no part of the longer token may show"
    assert seen[0] == f"token {REDACTED} | ['also {REDACTED}']", (
        "the message and extra must each show one marker per token"
    )


def test_nested_scope_filters_hide_a_longer_token_whole() -> None:
    """The root-handler filter uses the same combined set."""
    short = "token-0123456789abcdef"
    long = f"{short}9876543210"
    seen: list[str] = []

    class _Show(logging.Handler):
        """Render the message."""

        def emit(self, record: logging.LogRecord) -> None:
            """Remember the rendered record."""
            seen.append(self.format(record))

    handler = _Show()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        with _logged_scope((short,)), _logged_scope((long,)):
            # Built directly, so only the handler filters can redact it.
            handler.handle(logging.makeLogRecord({"msg": f"token {long}"}))
    finally:
        root.removeHandler(handler)

    assert seen == [f"token {REDACTED}"], "the filters must hide the token whole"
    assert not handler.filters, "the filters must be removed with their scopes"


class _Unrenderable:
    """An object whose text cannot be produced."""

    def __str__(self) -> str:
        """Fail to render."""
        message = "no text"
        raise RuntimeError(message)


def test_rendered_objects_in_extra_fields_are_redacted() -> None:
    """A ``Path`` (or any object) that would render the token is replaced."""
    seen: list[str] = []

    class _Show(logging.Handler):
        """Display the ``note`` and ``odd`` extras."""

        def emit(self, record: logging.LogRecord) -> None:
            """Remember the rendered record."""
            seen.append(self.format(record))

    handler = _Show()
    handler.setFormatter(logging.Formatter("%(note)s | %(odd)s"))
    target = logging.getLogger("lading.commands.publish")
    previous_level = target.level
    target.setLevel(logging.INFO)
    target.addHandler(handler)
    try:
        with _logged_scope((_LEAK,)):
            target.info(
                "event", extra={"note": Path(f"/work/{_LEAK}"), "odd": _Unrenderable()}
            )
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)

    assert _LEAK not in seen[0], "the rendered Path must not show the token"
    assert "<unrenderable>" in seen[0], "an object that cannot render is replaced"
    assert REDACTED in seen[0], "the redaction must show"


def test_secret_scope_alone_leaves_process_logging_unchanged() -> None:
    """Only the explicit logging boundary installs process-wide hooks."""
    original_factory = logging.getLogRecordFactory()
    original_make_record = logging.Logger.makeRecord
    with use_secrets((_LEAK,)):
        assert logging.getLogRecordFactory() is original_factory, "keep the factory"
        assert logging.Logger.makeRecord is original_make_record, "keep record creation"


def test_log_hooks_are_restored_after_nested_scopes() -> None:
    """The process-wide logging hooks are exactly as before once scopes end."""
    original_factory = logging.getLogRecordFactory()
    original_make_record = logging.Logger.makeRecord
    outer = _logged_scope((_LEAK,))
    inner = _logged_scope(("other-secret-value",))

    with outer:
        active_factory = logging.getLogRecordFactory()
        active_make_record = logging.Logger.makeRecord
        assert active_factory is not original_factory, (
            "the outer scope installs protection"
        )
        with inner:
            assert logging.getLogRecordFactory() is active_factory, (
                "overlapping scopes share the installed protection handle"
            )
            assert logging.Logger.makeRecord is active_make_record, (
                "overlapping scopes also share the extras hook"
            )
        assert logging.getLogRecordFactory() is active_factory, (
            "the outer scope's factory must remain after the inner one ends"
        )
    assert logging.getLogRecordFactory() is original_factory, "nested: factory restored"
    assert logging.Logger.makeRecord is original_make_record, (
        "nested: makeRecord restored"
    )


def test_log_hooks_keep_the_second_thread_protected_after_the_first_exits() -> None:
    """Preserve record creation and extra-field redaction across overlapping runs."""
    original_factory = logging.getLogRecordFactory()
    original_make_record = logging.Logger.makeRecord
    first_opened = threading.Event()
    both_active = threading.Barrier(2)
    first_closed = threading.Event()
    logger = logging.getLogger("lading.test.threaded")

    def first() -> None:
        """Leave the first scope while the second still depends on the hooks."""
        with _logged_scope(("first-thread-marker",)):
            first_opened.set()
            both_active.wait(timeout=5)
        first_closed.set()

    def second() -> logging.LogRecord:
        """Create a record without root handler filters after the first exit."""
        assert first_opened.wait(timeout=5), "the first scope must already be open"
        with _logged_scope((_LEAK,)):
            both_active.wait(timeout=5)
            assert first_closed.wait(timeout=5), "the first scope must have closed"
            return logger.makeRecord(
                logger.name,
                logging.INFO,
                __file__,
                0,
                "%s",
                (_LEAK,),
                None,
                extra={"note": _LEAK},
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(first)
        second_result = pool.submit(second)
        first_result.result()
        record = second_result.result()

    assert record.getMessage() == REDACTED, "the live scope still wraps the factory"
    assert vars(record)["note"] == REDACTED, "the live scope still wraps makeRecord"
    assert logging.getLogRecordFactory() is original_factory, "restore the factory"
    assert logging.Logger.makeRecord is original_make_record, "restore makeRecord"


def test_overlapping_scope_joins_handle_under_a_host_factory() -> None:
    """A host wrapper preserves both the active scope union and its own hook."""
    old_factory = logging.getLogRecordFactory()
    short = "illustrative-value"
    longer = f"{short}-suffix"
    logger = logging.getLogger("third_party.example")
    try:
        with _logged_scope((short,)):
            protected_factory = logging.getLogRecordFactory()

            def host_factory(*args: object, **kwargs: object) -> logging.LogRecord:
                """Apply the host wrapper over the existing protection."""
                return protected_factory(*args, **kwargs)

            logging.setLogRecordFactory(host_factory)
            with _logged_scope((longer,)):
                record = logger.makeRecord(
                    logger.name, logging.INFO, __file__, 0, "%s", (longer,), None
                )
                assert record.getMessage() == REDACTED, (
                    "replace the entire longer value"
                )
        assert logging.getLogRecordFactory() is host_factory, (
            "retain the host's wrapper"
        )
        record = logger.makeRecord(
            logger.name, logging.INFO, __file__, 0, "%s", (longer,), None
        )
        assert record.getMessage() == longer, (
            "leave an unrelated logger alone after exit"
        )
    finally:
        logging.setLogRecordFactory(old_factory)


def test_rich_tracebacks_use_redacted_exception_text() -> None:
    """A rich traceback handler cannot re-render the raw exception."""
    displayed = StringIO()
    # An ambient FORCE_COLOR would make Rich style individual characters and
    # split the text the assertions inspect, so pin this console as a file.
    handler = RichHandler(
        console=Console(file=displayed, width=100, force_terminal=False),
        rich_tracebacks=True,
    )
    logger = logging.getLogger("third_party.example")

    def fail() -> typ.NoReturn:
        """Raise a handled exception containing the example value."""
        message = f"operation failed with {_LEAK}"
        raise RuntimeError(message)

    logger.addHandler(handler)
    try:
        with _logged_scope((_LEAK,)):
            try:
                fail()
            except RuntimeError:
                logger.exception("handled example")
    finally:
        logger.removeHandler(handler)

    rendered = displayed.getvalue()
    assert "RuntimeError" in rendered, "preserve the visible exception"
    assert REDACTED in rendered, "show the replacement"
    assert _LEAK not in rendered, "the original exception data must remain hidden"
