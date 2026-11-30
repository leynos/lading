"""The E2E child runs with an exactly specified environment.

Every end-to-end scenario runs ``lading`` as a child of this process. A live
publish resolves registry credentials before it does anything else, so the
child's environment decides whether a scenario is reproducible. These cases
pin that contract: a token this process holds must never reach the child, and
the child must see the fixtures the helper installed.

The check runs a small Python program rather than ``lading`` because the
question is about the environment, not about publication. It reads back the
two facts that matter and prints them as JSON, so a leak is reported by name
instead of by an unrelated downstream failure.
"""

import json
import sys
import typing as typ
from pathlib import Path

from tests.e2e.helpers.e2e_steps_helpers import run_child_process

if typ.TYPE_CHECKING:
    import pytest

_ENVIRONMENT_PROBE = (
    "import json, os\n"
    "print(json.dumps({\n"
    "    'cargo_home': os.environ.get('CARGO_HOME'),\n"
    "    'registry': sorted(\n"
    "        name for name in os.environ\n"
    "        if name.startswith(('CARGO_REGISTRY_', 'CARGO_REGISTRIES_'))\n"
    "    ),\n"
    "    'workspace_root': os.environ.get('LADING_PROBE_WORKSPACE'),\n"
    "}))\n"
)


def _probe_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, typ.Any]:
    """Run an environment probe through the E2E helper and read its report.

    Parameters
    ----------
    tmp_path : Path
        Directory serving as both the repository and the workspace root.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to set the host token this test plants.

    Returns
    -------
    dict[str, typ.Any]
        The probe's report: the child's ``CARGO_HOME``, the registry variable
        names it inherited, and a marker read back through the workspace root.
    """
    monkeypatch.setenv("CARGO_REGISTRY_TOKEN", "host-token-must-not-leak")
    monkeypatch.setenv("CARGO_REGISTRIES_INTERNAL_TOKEN", "host-token-must-not-leak")
    monkeypatch.setenv("LADING_PROBE_WORKSPACE", str(tmp_path))
    probe = tmp_path / "probe.py"
    probe.write_text(_ENVIRONMENT_PROBE, encoding="utf-8")
    completed = run_child_process(tmp_path, sys.executable, str(probe))
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def test_host_registry_token_does_not_reach_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token the parent holds is absent from the child's environment."""
    report = _probe_environment(tmp_path, monkeypatch)

    assert report["registry"] == [], f"registry variables leaked: {report}"


def test_child_uses_the_temporary_cargo_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The child's ``CARGO_HOME`` is the fixture, not the developer's."""
    report = _probe_environment(tmp_path, monkeypatch)

    cargo_home = report["cargo_home"]
    assert cargo_home is not None, report
    assert Path(cargo_home).name.startswith("lading-e2e-cargo-home-"), report
    assert Path(cargo_home) != Path.home() / ".cargo", report


def test_unrelated_parent_variables_still_reach_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Filtering the registry variables does not strip the rest of the host.

    A child that lost ``PATH`` or the Python environment would be as broken as
    one that inherited a token, and both failures look like a pod problem
    rather than a fixture problem.
    """
    report = _probe_environment(tmp_path, monkeypatch)

    assert report["workspace_root"] == str(tmp_path), report
