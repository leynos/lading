"""``lading publish --summary-json`` forwarding.

The flag carries a per-crate outcome report destination through the CLI to
``publish.run``. It is separate from the other publish flag cases because the
path is resolved by the workspace, not by the CLI: the command must forward it
unresolved so a relative path is interpreted against the workspace root.
"""

import dataclasses as dc
from pathlib import Path

import pytest

from lading import cli
from lading.commands import publish as publish_command
from tests.helpers.cli_workspace import make_workspace


@dc.dataclass(frozen=True, slots=True)
class _SummaryJsonCase:
    """One CLI invocation and the summary path it must forward."""

    extra_args: tuple[str, ...]
    env: dict[str, str]
    expected: Path | None


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            _SummaryJsonCase((), {}, expected=None),
            id="default-off",
        ),
        pytest.param(
            _SummaryJsonCase(
                ("--summary-json", "out/summary.json"),
                {},
                expected=Path("out/summary.json"),
            ),
            id="flag",
        ),
        pytest.param(
            _SummaryJsonCase(
                (),
                {"LADING_SUMMARY_JSON": "out/summary.json"},
                expected=Path("out/summary.json"),
            ),
            id="env",
        ),
        pytest.param(
            _SummaryJsonCase(
                ("--summary-json", "cli.json"),
                {"LADING_SUMMARY_JSON": "env.json"},
                expected=Path("cli.json"),
            ),
            id="flag-overrides-env",
        ),
    ],
)
def test_publish_cli_passes_summary_json_flag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case: _SummaryJsonCase,
) -> None:
    """The summary report flag and its environment default reach the command."""
    monkeypatch.delenv("LADING_SUMMARY_JSON", raising=False)
    for name, value in case.env.items():
        monkeypatch.setenv(name, value)
    workspace_graph = make_workspace(tmp_path.resolve())
    captured_options: dict[str, publish_command.PublishOptions] = {}

    def fake_run(
        workspace_root: Path,
        configuration: object,
        workspace_model: object,
        *,
        options: publish_command.PublishOptions | None = None,
    ) -> str:
        """Record the publish options the CLI forwards, asserting presence."""
        del workspace_root, configuration, workspace_model
        assert options is not None, "publish.run must receive options"
        captured_options["options"] = options
        return "publish"

    monkeypatch.setattr(publish_command, "run", fake_run)
    monkeypatch.setattr(cli, "load_workspace", lambda _: workspace_graph)

    exit_code = cli.main([
        "--workspace-root",
        str(tmp_path),
        "publish",
        *case.extra_args,
    ])

    assert exit_code == 0, "publish should succeed with the stubbed run"
    assert captured_options["options"].summary_json == case.expected, (
        "--summary-json must be forwarded unresolved; the workspace resolves it"
    )
