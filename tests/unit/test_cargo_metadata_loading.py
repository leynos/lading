"""Tests for loading cargo metadata payloads."""

import collections.abc as cabc
import json
import textwrap
import typing as typ

import pytest

from lading.runtime import CaptureControls, CommandSpawnError, coerce_text
from lading.workspace import (
    CargoExecutableNotFoundError,
    CargoMetadataError,
    WorkspaceGraph,
    load_cargo_metadata,
    load_workspace,
)
from lading.workspace import metadata as metadata_module
from tests.helpers.workspace_helpers import install_cargo_stub
from tests.helpers.workspace_metadata import ErrorScenario

_METADATA_PAYLOAD: typ.Final[dict[str, typ.Any]] = {
    "workspace_root": "./",
    "packages": [],
}

if typ.TYPE_CHECKING:
    from pathlib import Path

    from cmd_mox import CmdMox


@pytest.mark.parametrize(
    "output_data",
    [
        pytest.param(
            (json.dumps(_METADATA_PAYLOAD), ""),
            id="text",
        ),
        pytest.param(
            (json.dumps(_METADATA_PAYLOAD).encode("utf-8"), b""),
            id="bytes",
        ),
    ],
)
def test_load_cargo_metadata_handles_stdout_variants(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    output_data: tuple[str | bytes, str | bytes],
) -> None:
    """Successful invocations should return parsed JSON for text and byte streams."""
    install_cargo_stub(cmd_mox, monkeypatch)
    stdout_data, stderr_data = output_data
    # cmd-mox's ``CommandDouble.returns`` declares text-only streams, but its
    # in-process dispatch hands the stored object straight back from
    # ``_handle_invocation``; the probe in this suite's history confirmed bytes
    # survive that path unchanged. Asserting the annotation here is what lets
    # the byte variant reach ``coerce_text``, which is the boundary under test.
    cmd_mox.mock("cargo").with_args("metadata", "--format-version", "1").returns(
        exit_code=0,
        stdout=typ.cast("str", stdout_data),
        stderr=typ.cast("str", stderr_data),
    )

    result = load_cargo_metadata(tmp_path)

    assert result == _METADATA_PAYLOAD, (
        "text and byte stdout must both decode to the same parsed metadata"
    )


def test_load_cargo_metadata_suppresses_stdout_echo(tmp_path: Path) -> None:
    """Cargo metadata captures JSON without echoing it to the terminal."""
    echo_flags: list[bool] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the runner cwd and return the metadata payload as JSON."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env
        echo_flags.append(echo_stdout)
        return 0, json.dumps(_METADATA_PAYLOAD), ""

    result = load_cargo_metadata(tmp_path, runner=runner)

    assert result == _METADATA_PAYLOAD, (
        "suppressing the stdout echo must not change the returned metadata"
    )
    assert echo_flags == [False], (
        "the metadata runner must be invoked with echo_stdout disabled"
    )


def test_load_cargo_metadata_missing_executable(
    tmp_path: Path,
) -> None:
    """Absent ``cargo`` binaries should raise ``CargoExecutableNotFoundError``."""

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the runner cwd and return the metadata payload as JSON."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, cwd, env, echo_stdout
        program = "cargo"
        raise CommandSpawnError(program, FileNotFoundError(program))

    with pytest.raises(CargoExecutableNotFoundError):
        load_cargo_metadata(tmp_path, runner=runner)


def test_load_cargo_metadata_error_decodes_byte_streams(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Failure messages should be decoded when provided as bytes."""
    install_cargo_stub(cmd_mox, monkeypatch)
    cmd_mox.mock("cargo").with_args("metadata", "--format-version", "1").returns(
        exit_code=101,
        # See ``test_load_cargo_metadata_handles_stdout_variants``: cmd-mox
        # returns the stored object verbatim, so a byte stderr really does
        # reach the loader's decode path despite the text-only annotation.
        stdout=typ.cast("str", b""),
        stderr=typ.cast("str", b"manifest missing"),
    )

    with pytest.raises(CargoMetadataError) as excinfo:
        load_cargo_metadata(tmp_path)

    assert "manifest missing" in str(excinfo.value), (
        "byte stderr must be decoded into the CargoMetadataError message"
    )


def test_metadata_coerce_text_decodes_bytes() -> None:
    """Binary output is decoded using UTF-8 with replacement semantics."""
    alpha = "\N{GREEK SMALL LETTER ALPHA}"
    encoded = alpha.encode()
    assert coerce_text(encoded) == alpha, (
        "valid UTF-8 bytes must decode to their original text"
    )

    binary = b"foo\xff"
    assert coerce_text(binary) == "foo\ufffd", (
        "undecodable bytes must be replaced rather than raising"
    )


@pytest.mark.parametrize(
    "scenario",
    [
        pytest.param(
            ErrorScenario(
                exit_code=101,
                stdout="",
                stderr="could not read manifest",
                expected_message="could not read manifest",
            ),
            id="non_zero_exit_with_stderr",
        ),
        pytest.param(
            ErrorScenario(
                exit_code=101,
                stdout="",
                stderr="",
                expected_message="cargo metadata exited with status 101",
            ),
            id="non_zero_exit_empty_output",
        ),
        pytest.param(
            ErrorScenario(
                exit_code=0,
                stdout="[]",
                stderr="",
                expected_message="non-object",
            ),
            id="non_object_json",
        ),
        pytest.param(
            ErrorScenario(
                exit_code=0,
                stdout="{]",
                stderr="",
                expected_message="invalid JSON",
            ),
            id="malformed_json",
        ),
    ],
)
def test_load_cargo_metadata_error_scenarios(
    cmd_mox: CmdMox,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scenario: ErrorScenario,
) -> None:
    """Error cases should raise :class:`CargoMetadataError` with detail."""
    install_cargo_stub(cmd_mox, monkeypatch)
    cmd_mox.mock("cargo").with_args("metadata", "--format-version", "1").returns(
        exit_code=scenario.exit_code,
        stdout=scenario.stdout,
        stderr=scenario.stderr,
    )

    with pytest.raises(CargoMetadataError) as excinfo:
        load_cargo_metadata(tmp_path)

    assert scenario.expected_message in str(excinfo.value), (
        "the CargoMetadataError must carry the diagnostic for this "
        "cargo metadata failure"
    )


def test_load_workspace_invokes_metadata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Ensure ``load_workspace`` converts metadata into a graph."""
    crate_manifest = tmp_path / "crate" / "Cargo.toml"
    crate_manifest.parent.mkdir(parents=True)
    crate_manifest.write_text(
        textwrap.dedent(
            """
            [package]
            name = "crate"
            version = "0.1.0"
            readme.workspace = true
            """
        ).strip()
    )
    metadata = {
        "workspace_root": str(tmp_path),
        "packages": [
            {
                "name": "crate",
                "version": "0.1.0",
                "id": "crate-id",
                "manifest_path": str(crate_manifest),
                "dependencies": [],
                "publish": None,
            }
        ],
        "workspace_members": ["crate-id"],
    }

    def _fake_load_cargo_metadata(
        workspace_root: Path | str | None = None,
        *,
        query: object = None,
        redact: cabc.Callable[[str], str] = str,
    ) -> dict[str, typ.Any]:
        """Return the canned payload through the ordinary metadata call."""
        assert redact is str, "ordinary discovery must use the default formatter"
        return metadata

    monkeypatch.setattr(
        metadata_module, "load_cargo_metadata", _fake_load_cargo_metadata
    )

    graph = load_workspace(tmp_path)

    assert isinstance(graph, WorkspaceGraph), (
        "load_workspace must return a WorkspaceGraph rather than raw metadata"
    )
    assert graph.crates[0].name == "crate", (
        "the graph must expose the package name from the metadata payload"
    )


def test_load_cargo_metadata_passes_resolved_cwd(tmp_path: Path) -> None:
    """``load_cargo_metadata`` should invoke the runner in the workspace root."""
    payload = {
        "packages": [],
        "workspace_root": str(tmp_path),
        "workspace_members": [],
    }
    recorded_cwd: list[Path | None] = []

    def runner(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Record the runner cwd and return the metadata payload as JSON."""
        echo_stdout = True if controls is None else controls.echo_stdout
        del command, env, echo_stdout
        recorded_cwd.append(cwd)
        return 0, json.dumps(payload), ""

    result = load_cargo_metadata(tmp_path, runner=runner)

    assert result == payload, "the workspace-root payload must round-trip unchanged"
    assert recorded_cwd == [tmp_path.resolve()], (
        "cargo metadata must run from the resolved workspace root"
    )
