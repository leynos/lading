"""Pin checked-publish formatting using harmless diagnostic text."""

import traceback
import typing as typ
from pathlib import Path

import pytest
from cyclopts import CycloptsError

from lading import cli_entrypoint
from lading.commands.cargo_output_adapter import CargoSubprocessResult
from lading.commands.lockfile import validate_lockfile_freshness
from lading.commands.publish_digest_config import CargoEnvironment
from lading.commands.publish_errors import ArchiveUnavailableError
from lading.commands.publish_failure_message import format_cargo_failure_detail
from lading.commands.publish_preflight import _build_cargo_error_message
from lading.commands.publish_sccache_stats import SccacheQueryError
from lading.commands.publish_target_dir import CargoTargetLocator
from lading.utils.redaction import REDACTED
from lading.utils.secret_scope import SecretScope, use_secrets
from lading.workspace.metadata import CargoMetadataInvocationError

if typ.TYPE_CHECKING:
    import collections.abc as cabc

_DISPLAY_MARKER = " illustrative phrase "


def test_active_cli_scope_formats_backend_diagnostics_before_rendering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dispatch supplies a formatter that gives the console safe plain text."""
    emitted: list[str] = []

    def app(
        tokens: cabc.Sequence[str],
        *,
        error_formatter: cabc.Callable[[CycloptsError], CycloptsError],
    ) -> typ.NoReturn:
        """Return a normal parser diagnostic through the supplied formatter."""
        del tokens
        error = CycloptsError(msg=f"Example text with{_DISPLAY_MARKER}inside.")
        emitted.append(str(error_formatter(error)))
        raise SystemExit(1)

    monkeypatch.setattr(cli_entrypoint, "app", app)
    with use_secrets((_DISPLAY_MARKER,)) as scope:
        assert (
            cli_entrypoint._dispatch_and_print(("publish",), redact=scope.redact) == 1
        ), "the parser's exit status must be preserved"

    assert emitted == [f"Example text with{REDACTED}inside."], (
        "the console formatter should receive the redacted diagnostic"
    )


@pytest.mark.parametrize("result", ["metadata", "package", "preflight", "cache"])
def test_formatting_preserves_whitespace_until_the_display_value_is_replaced(
    result: str,
) -> None:
    """Formatting and exception display both use the complete marked value."""
    scope = SecretScope((_DISPLAY_MARKER,))
    match result:
        case "metadata":
            error = CargoMetadataInvocationError(
                1, "example", _DISPLAY_MARKER, redact=scope.redact
            )
        case "package":
            error = RuntimeError(
                format_cargo_failure_detail(
                    "package",
                    "example",
                    CargoSubprocessResult(1, "", _DISPLAY_MARKER),
                    redact=scope.redact,
                )
            )
        case "preflight":
            error = RuntimeError(
                _build_cargo_error_message(
                    "check",
                    CargoSubprocessResult(1, "", _DISPLAY_MARKER),
                    redact=scope.redact,
                )
            )
        case _:
            error = SccacheQueryError(
                Path("sccache"), 1, ("", _DISPLAY_MARKER), redact=scope.redact
            )

    with pytest.raises(type(error)) as raised:
        raise error
    rendered = "".join(traceback.format_exception(raised.value))
    assert REDACTED in str(error), "the error text should contain the marker"
    assert _DISPLAY_MARKER.strip() not in rendered, (
        "formatting the diagnostic must not reveal the replaced value"
    )


def test_target_locator_redacts_before_shortening(
    tmp_path: Path,
) -> None:
    """A diagnostic whose complete value includes whitespace is masked first."""

    def metadata(*_args: object, **_kwargs: object) -> tuple[int, str, str]:
        """Return the component's synthetic diagnostic."""
        return 1, "", _DISPLAY_MARKER

    with (
        use_secrets((_DISPLAY_MARKER,)) as scope,
        pytest.raises(ArchiveUnavailableError) as raised,
    ):
        CargoTargetLocator(metadata, scope.redact).load_and_cache(tmp_path)

    assert REDACTED in str(raised.value), "the target lookup should show the marker"


def test_environment_repr_omits_values_set_aside_for_redaction() -> None:
    """Assertion diagnostics should show configuration without held values."""
    environment = CargoEnvironment("test-registry", None, (_DISPLAY_MARKER,))

    rendered = repr(environment)
    assert "test-registry" in rendered, "ordinary configuration remains visible"
    assert _DISPLAY_MARKER not in rendered, "the known value belongs to the redactor"


def test_lockfile_classifies_the_raw_diagnostic_and_formats_the_display(
    tmp_path: Path,
) -> None:
    """Redaction can change the displayed phrase without changing its meaning."""
    phrase = " needs to be updated "
    message = f"lockfile{phrase}with --locked"

    def metadata(*_args: object, **_kwargs: object) -> tuple[int, str, str]:
        """Return a standard lockfile freshness diagnostic."""
        return 1, "", message

    with use_secrets((phrase,)) as scope:
        result = validate_lockfile_freshness(
            tmp_path / "Cargo.toml", metadata, redact=scope.redact
        )

    assert result.is_stale, "the classifier must inspect the raw wording"
    assert result.detail == f"lockfile{REDACTED}with --locked", (
        "the report should contain only display-safe wording"
    )
