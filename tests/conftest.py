"""Pytest configuration for the lading test-suite."""

import collections.abc as cabc
import os
import textwrap
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from lading.utils import metrics

#: No property in this suite asserts how long its work takes, so Hypothesis's
#: 200 ms per-example deadline only turns host load into false failures. Register
#: and load the profile here, at import time, because ``@settings`` decorators
#: and module-level ``settings(...)`` objects capture the active defaults when
#: their module is imported. An explicit ``--hypothesis-profile`` still replaces
#: this profile.
#:
#: The profile inherits whichever built-in profile Hypothesis activated first:
#: ``ci`` when it detects a CI environment, otherwise ``default``. That keeps CI
#: behaviour (derandomization, no example database, ``too_slow`` suppression)
#: unchanged; only the deadline is overridden.
_INHERITED_HYPOTHESIS_PROFILE = settings.get_current_profile_name()
settings.register_profile("lading", deadline=None)
settings.load_profile("lading")

#: mutmut runs the suite more than once in one process, so a property written as
#: a method meets a second instance and fails ``differing_executors``. Only under
#: mutmut, which sets ``MUTANT_UNDER_TEST``, is that check also suppressed.
if "MUTANT_UNDER_TEST" in os.environ:
    settings.register_profile(
        "lading-mutmut",
        parent=settings.get_profile("lading"),
        suppress_health_check=(
            *settings.get_profile("lading").suppress_health_check,
            HealthCheck.differing_executors,
        ),
    )
    settings.load_profile("lading-mutmut")


@pytest.fixture(scope="session")
def inherited_hypothesis_profile_name() -> str:
    """Return the name of the Hypothesis profile the suite profile extends.

    Returns
    -------
    str
        ``"ci"`` or ``"default"``, whichever profile was active when
        ``tests/conftest.py`` registered ``lading``.

    Raises
    ------
    RuntimeError
        If Hypothesis reported no active profile before this module ran.
    """
    inherited = _INHERITED_HYPOTHESIS_PROFILE
    if inherited is None:  # pragma: no cover - Hypothesis always installs one
        message = "Hypothesis must load a default profile before conftest runs"
        raise RuntimeError(message)
    return inherited


pytest_plugins = (
    "cmd_mox.pytest_plugin",
    "tests.bdd.steps.bump_documentation_fixtures",
    "tests.bdd.steps.bump_output_steps",
    "tests.bdd.steps.config_fixtures",
    "tests.bdd.steps.documentation_config_fixtures",
    "tests.bdd.steps.documentation_command_fixtures",
    "tests.bdd.steps.manifest_fixtures",
    "tests.bdd.steps.metadata_fixtures",
    "tests.bdd.steps.readme_formatter_steps",
    "tests.bdd.steps.test_bump_steps",
    "tests.bdd.steps.test_bump_lockfile_steps",
    "tests.bdd.steps.test_documentation_steps",
    "tests.bdd.steps.test_publish_fixtures",
    "tests.bdd.steps.test_publish_credentials_then_steps",
    "tests.bdd.steps.publish_metadata_fixtures",
    "tests.bdd.steps.test_publish_given_steps",
    "tests.bdd.steps.test_publish_when_steps",
    "tests.bdd.steps.test_publish_diagnostics_then_steps",
    "tests.bdd.steps.test_publish_digest_steps",
    "tests.bdd.steps.test_publish_invocation_order_then_steps",
    "tests.bdd.steps.test_publish_plan_then_steps",
    "tests.bdd.steps.test_publish_preflight_then_steps",
    "tests.bdd.steps.test_publish_sccache_then_steps",
    "tests.bdd.steps.test_publish_staged_manifest_then_steps",
    "tests.bdd.steps.test_publish_skip_steps",
    "tests.e2e.steps.test_e2e_steps",
    "tests.e2e.steps.test_e2e_dirty_steps",
    "tests.e2e.steps.test_e2e_publish_steps",
    "tests.bdd.steps.test_bump_docs_steps",
)


@pytest.fixture
def repo_root() -> Path:
    """Return the repository root directory.

    Returns
    -------
    Path
        Absolute path to the repository root.

    Examples
    --------
    >>> def test_reads_project(repo_root):  # doctest: +SKIP
    ...     assert (repo_root / "pyproject.toml").exists()
    """
    return Path(__file__).resolve().parent.parent


@pytest.fixture
def reset_process_metrics() -> cabc.Iterator[None]:
    """Reset process-local metrics around a test that inspects them."""
    metrics.reset()
    yield
    metrics.reset()


@pytest.fixture(autouse=True)
def _no_staging_leaks(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> cabc.Iterator[None]:
    """Fail the test that leaves a staged workspace behind.

    Each test gets its own temporary directory, so a leaked
    ``lading-publish-*`` tree is attributed to the test that created it rather
    than discovered months later as 214 GB on a shared host (issue #269).

    Both ``tempfile.tempdir`` and ``TMPDIR`` are set, because neither alone
    covers the suite. ``tempfile`` caches the resolved directory on first use,
    so the environment variable has no effect on this process mid-session; and
    the attribute is process-local, so it has no effect on the lading
    subprocesses the command-line scenarios start.

    Yields
    ------
    None
        Control, while the temporary directory is redirected.

    Raises
    ------
    AssertionError
        If the test left a staged workspace behind.
    """
    import tempfile

    staging_area = tmp_path_factory.mktemp("tmpdir")
    monkeypatch.setattr(tempfile, "tempdir", str(staging_area))
    monkeypatch.setenv("TMPDIR", str(staging_area))
    yield
    leaked = sorted(staging_area.glob("lading-publish-*"))
    if leaked:
        message = f"staged workspaces left behind: {leaked}"
        raise AssertionError(message)


@pytest.fixture(autouse=True)
def _restore_workspace_env() -> cabc.Iterator[None]:
    """Ensure tests do not leak ``LADING_WORKSPACE_ROOT`` between runs."""
    from lading.cli import WORKSPACE_ROOT_ENV_VAR

    original = os.environ.get(WORKSPACE_ROOT_ENV_VAR)
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(WORKSPACE_ROOT_ENV_VAR, None)
        else:
            os.environ[WORKSPACE_ROOT_ENV_VAR] = original


@pytest.fixture
def write_config(tmp_path: Path) -> cabc.Callable[[str], Path]:
    """Return a helper that writes ``lading.toml`` into ``tmp_path``.

    Parameters
    ----------
    tmp_path : Path
        Per-test temporary directory provided by pytest.

    Returns
    -------
    cabc.Callable[[str], Path]
        Callable that writes the given body and returns the config path.

    Examples
    --------
    >>> def test_writes_config(write_config):  # doctest: +SKIP
    ...     path = write_config("[bump]")
    ...     assert path.read_text().startswith("[bump]")
    """
    from lading import config as config_module

    def _write(body: str) -> Path:
        """Write the dedented config body to lading.toml and return its path."""
        config_path = tmp_path / config_module.CONFIG_FILENAME
        config_path.write_text(textwrap.dedent(body).lstrip())
        return config_path

    return _write


@pytest.fixture
def write_fixture_manifest() -> cabc.Callable[[Path, str, str], Path]:
    """Return a writer for temporary Cargo manifests used by unit tests.

    Returns
    -------
    cabc.Callable[[Path, str, str], Path]
        Callable accepting a workspace root, relative manifest path, and TOML
        content, then returning the written path.

    Examples
    --------
    This example needs pytest's ``tmp_path`` fixture, so it is illustrative
    rather than a runnable doctest:

    .. code-block:: python

        def test_fixture_manifest(tmp_path, write_fixture_manifest):
            path = write_fixture_manifest(
                tmp_path, "fixture/Cargo.toml", "[package]"
            )
            assert path.read_text() == "[package]"
    """

    def write(root: Path, relative_path: str, content: str) -> Path:
        """Write a fixture manifest beneath the supplied workspace root."""
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    return write


@pytest.fixture
def minimal_config(write_config: cabc.Callable[[str], Path]) -> Path:
    """Persist a representative configuration file for CLI exercises.

    Parameters
    ----------
    write_config : cabc.Callable[[str], Path]
        Helper fixture that writes a config body and returns its path.

    Returns
    -------
    Path
        Path to the written configuration file.

    Examples
    --------
    >>> def test_loads_minimal(minimal_config):  # doctest: +SKIP
    ...     assert minimal_config.name == "lading.toml"
    """
    return write_config(
        """
        [bump]
        [publish]
        strip_patches = "all"
        """
    )
