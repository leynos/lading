"""Unit tests for the ``lading publish --require-tag`` flag.

The flag is deliberately tri-state and has no environment variable, so these
tests pin all three states plus the configuration-only route. Resolution
against ``publish.provenance.require_tag`` belongs to the publish command and
is covered with the provenance policy tests.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading import cli
from lading import config as config_module
from lading.commands import publish as publish_command

if typ.TYPE_CHECKING:
    from lading.workspace import WorkspaceCrate, WorkspaceGraph

PROVENANCE_ENABLED_CONFIG = "[publish.provenance]\nrequire_tag = true\n"


@dc.dataclass(frozen=True, slots=True)
class _RequireTagCase:
    """One CLI invocation and the flag value it must forward."""

    extra_args: tuple[str, ...] = ()
    config_text: str | None = None
    env: dict[str, str] = dc.field(default_factory=dict)
    expected_flag: bool | None = None
    expected_configured: bool = False


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(_RequireTagCase(), id="omitted"),
        pytest.param(
            _RequireTagCase(extra_args=("--require-tag",), expected_flag=True),
            id="flag",
        ),
        pytest.param(
            _RequireTagCase(extra_args=("--no-require-tag",), expected_flag=False),
            id="negative-flag",
        ),
        pytest.param(
            _RequireTagCase(
                config_text=PROVENANCE_ENABLED_CONFIG, expected_configured=True
            ),
            id="configuration-only",
        ),
        pytest.param(
            _RequireTagCase(
                env={"LADING_REQUIRE_TAG": "1"},
            ),
            id="no-environment-variable",
        ),
        pytest.param(
            _RequireTagCase(
                extra_args=("--require-tag",),
                config_text=PROVENANCE_ENABLED_CONFIG,
                expected_flag=True,
                expected_configured=True,
            ),
            id="flag-with-configuration",
        ),
    ],
)
def test_publish_cli_forwards_the_require_tag_flag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case: _RequireTagCase,
    make_workspace: cabc.Callable[..., WorkspaceGraph],
    make_crate: cabc.Callable[..., WorkspaceCrate],
) -> None:
    """Only the flag sets the override; the setting stays the command's input."""
    monkeypatch.delenv("LADING_REQUIRE_TAG", raising=False)
    for name, value in case.env.items():
        monkeypatch.setenv(name, value)
    if case.config_text is not None:
        (tmp_path / config_module.CONFIG_FILENAME).write_text(
            case.config_text, encoding="utf-8"
        )
    root = tmp_path.resolve()
    workspace_graph = make_workspace(root, make_crate(root, "crate"))
    captured: dict[str, object] = {}

    def fake_run(
        workspace_root: Path,
        configuration: config_module.LadingConfig,
        workspace_model: object,
        *,
        options: publish_command.PublishOptions | None = None,
    ) -> str:
        """Capture the publish inputs the CLI passes and return a canned result."""
        del workspace_root, workspace_model
        captured["options"] = options
        captured["configuration"] = configuration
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
    options = captured["options"]
    assert isinstance(options, publish_command.PublishOptions), (
        "the CLI must pass a PublishOptions instance"
    )
    assert options.require_tag is case.expected_flag, (
        "the CLI must forward the tri-state flag unchanged"
    )
    configuration = captured["configuration"]
    assert isinstance(configuration, config_module.LadingConfig), (
        "the CLI must pass the loaded configuration through"
    )
    assert configuration.publish.provenance.require_tag is case.expected_configured, (
        "only the configuration file may enable the setting"
    )
    assert configuration.publish.provenance.remote == "origin", (
        "the remote default must survive an unrelated table"
    )
    assert configuration.publish.provenance.tag_pattern == "v{version}", (
        "the tag pattern default must survive an unrelated table"
    )
