"""Shared fixtures and helpers for publish and bump unit tests.

Publish tests rely on the workspace/config factory fixtures and the
``disable_publish_preflight`` stub. Bump tests rely on
``stub_lockfile_regeneration``, which is scoped to the modules listed in
``_LOCKFILE_STUB_MODULES``.
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest
import tomlkit

from lading import config as config_module
from lading.commands import bump, publish, publish_preflight
from lading.commands.publish_preflight import _run_preflight_checks as _real_preflight
from lading.workspace import WorkspaceCrate, WorkspaceDependency, WorkspaceGraph

# These modules drive ``bump.run`` to exercise manifest updates, documentation
# rewriting, and the rebuild_lockfiles resolution logic -- none of which need
# Cargo to actually build or regenerate lockfiles. The stub is scoped to them by
# module name so it suppresses shelling out to Cargo for these manifest- and
# resolution-focused tests while never shadowing ``test_bump_lockfiles``, which
# exercises the real ``regenerate_lockfiles`` to verify lockfile-generation
# mechanics.
_LOCKFILE_STUB_MODULES = frozenset({
    "test_bump_manifest_updates",
    "test_bump_documentation_updates",
    "test_bump_documentation_previews",
    "test_bump_docs_exclusions_workflow",
    "test_bump_context_properties",
    "test_bump_result_formatting",
    "test_bump_lockfile_rebuild",
    "test_bump_rebuild_lockfiles_resolution",
})


@dc.dataclass(frozen=True, slots=True)
class _CrateSpec:
    """Describe how a temporary workspace crate should be created."""

    publish: bool = True
    dependencies: tuple[WorkspaceDependency, ...] = ()
    readme_workspace: bool = False


class _CrateFactory(typ.Protocol):
    """Materialise a temporary workspace crate.

    A `Callable` alias cannot describe this factory: callers may omit the
    spec entirely, and a `Callable[[Path, str, _CrateSpec | None], ...]`
    shorthand declares all three parameters required.
    """

    def __call__(
        self,
        root: Path,
        name: str,
        spec: _CrateSpec | None = None,
    ) -> WorkspaceCrate:
        """Write the named crate's manifest beneath *root* and return it."""
        ...


class _WorkspaceFactory(typ.Protocol):
    """Assemble a workspace graph from zero or more crates.

    The factory is variadic -- it materialises a default crate when called with
    none -- so a fixed-arity `Callable` alias misstates the contract.
    """

    def __call__(self, root: Path, *crates: WorkspaceCrate) -> WorkspaceGraph:
        """Return a graph over *crates* rooted at *root*."""
        ...


@dc.dataclass(frozen=True, slots=True)
class PublishFixtures:
    """Bundle reusable publish helpers to trim fixture fan-out."""

    tmp_path: Path
    make_crate: _CrateFactory
    make_workspace: _WorkspaceFactory
    make_config: cabc.Callable[..., config_module.LadingConfig]
    make_dependency: cabc.Callable[[str], WorkspaceDependency]
    publish_options: publish.PublishOptions


type PlanningFixtures = PublishFixtures
type PreparationFixtures = PublishFixtures
type PrepareWorkspaceFixtures = PublishFixtures


@pytest.fixture(autouse=True)
def restore_root_logger() -> cabc.Iterator[None]:
    """Restore the root logger's configuration after every test.

    ``lading.cli.main`` installs a named handler on the root logger and leaves
    it in place. A test that invokes the CLI without restoring the previous
    handlers makes any later test that captures log output fail, and which
    test that is depends on collection order. Restoration is automatic rather
    than opt-in because a new test that calls the CLI would otherwise
    reintroduce the leak silently.

    Yields
    ------
    None
        Control returns to the test with the root logger untouched.
    """
    import logging

    root_logger = logging.getLogger()
    prior_handlers = list(root_logger.handlers)
    prior_level = root_logger.level
    prior_propagation = root_logger.propagate
    try:
        yield
    finally:
        for handler in list(root_logger.handlers):
            root_logger.removeHandler(handler)
        for handler in prior_handlers:
            root_logger.addHandler(handler)
        root_logger.setLevel(prior_level)
        root_logger.propagate = prior_propagation


@pytest.fixture(autouse=True)
def disable_publish_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub publish pre-flight checks for tests that do not exercise them."""
    monkeypatch.setattr(
        publish_preflight,
        "_run_preflight_checks",
        lambda *_args, **_kwargs: None,
    )


@pytest.fixture
def enable_publish_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore publish pre-flight checks for public command integration tests."""
    monkeypatch.setattr(
        publish_preflight,
        "_run_preflight_checks",
        _real_preflight,
    )


@pytest.fixture(autouse=True)
def stub_lockfile_regeneration(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stub lockfile operations for manifest-focused bump test modules.

    Parameters
    ----------
    request : pytest.FixtureRequest
        Active test request used to identify the containing test module.
    monkeypatch : pytest.MonkeyPatch
        Fixture used to replace lockfile discovery and regeneration helpers.

    Notes
    -----
    Modules outside ``_LOCKFILE_STUB_MODULES`` are left unchanged; selected
    modules receive deterministic helpers that avoid invoking Git or Cargo.

    Examples
    --------
    For a test module listed in ``_LOCKFILE_STUB_MODULES``, pytest applies this
    fixture automatically:

    ```python
    manifests = ("crates/example/Cargo.toml",)
    merged = bump.bump_lockfiles.merge_discovered_manifests(tmp_path, manifests)
    assert merged == manifests
    assert bump.bump_lockfiles.regenerate_lockfiles(tmp_path, merged) == ()
    ```

    The scoped replacements mean neither Git discovery nor Cargo regeneration
    runs in those manifest-focused test modules.

    """
    if request.module.__name__.rsplit(".", 1)[-1] not in _LOCKFILE_STUB_MODULES:
        return
    monkeypatch.setattr(
        bump.bump_lockfiles,
        "merge_discovered_manifests",
        lambda _root, manifests, **_kwargs: tuple(manifests),
    )
    monkeypatch.setattr(
        bump.bump_lockfiles,
        "regenerate_lockfiles",
        lambda *_args, **_kwargs: (),
    )
    # The pipeline now consumes the repository port's plan methods rather than
    # the module-level helpers above, so both surfaces are stubbed.
    from lading.commands.bump_lockfile_planning import LockfilePlan

    def empty_plan(
        _repository: object,
        workspace_root: Path,
        _manifests: object,
    ) -> LockfilePlan:
        """Return a plan with no lockfile work."""
        return LockfilePlan(root=workspace_root, manifests=(), lockfiles=())

    monkeypatch.setattr(
        bump.bump_lockfiles.CargoLockfileRepository,
        "plan_lockfiles",
        empty_plan,
    )
    monkeypatch.setattr(
        bump.bump_lockfiles.CargoLockfileRepository,
        "regenerate_planned",
        lambda _repository, _plan: (),
    )


@pytest.fixture
def make_config() -> cabc.Callable[..., config_module.LadingConfig]:
    """Return a factory for publish-friendly configuration objects.

    Returns
    -------
    Callable[..., config_module.LadingConfig]
        A factory that builds configuration objects for tests.

    Examples
    --------
    >>> def test_excludes_are_forwarded(make_config):  # doctest: +SKIP
    ...     config = make_config(preflight_test_exclude=("skip-me",))
    ...     assert config.preflight.test_exclude == ("skip-me",)
    """

    def _make_config(
        *,
        preflight_test_exclude: tuple[str, ...] | None = None,
        preflight_unit_tests_only: bool = False,
        exclude: tuple[str, ...] = (),
        order: tuple[str, ...] = (),
    ) -> config_module.LadingConfig:
        """Build a LadingConfig from publish and preflight test settings."""
        publish_table = config_module.PublishConfig(
            strip_patches="all", exclude=exclude, order=order
        )
        preflight_config = config_module.PreflightConfig(
            test_exclude=()
            if preflight_test_exclude is None
            else preflight_test_exclude,
            unit_tests_only=preflight_unit_tests_only,
        )
        return config_module.LadingConfig(
            publish=publish_table,
            preflight=preflight_config,
        )

    return _make_config


@pytest.fixture
def make_crate() -> _CrateFactory:
    """Return a factory that materialises temporary workspace crates.

    Returns
    -------
    _CrateFactory
        A factory that writes crate manifests and returns crate records.

    Examples
    --------
    >>> def test_crate_is_named(make_crate, tmp_path):  # doctest: +SKIP
    ...     crate = make_crate(tmp_path, "alpha")
    ...     assert crate.name == "alpha"
    """

    def _make_crate(
        root: Path, name: str, spec: _CrateSpec | None = None
    ) -> WorkspaceCrate:
        """Write a crate manifest under root and return its WorkspaceCrate record."""
        active_spec = _CrateSpec() if spec is None else spec

        root.mkdir(parents=True, exist_ok=True)
        crate_root = root / name
        crate_root.mkdir(parents=True, exist_ok=True)
        manifest = crate_root / "Cargo.toml"

        package_table = tomlkit.table()
        package_table.add("name", name)
        package_table.add("version", "0.1.0")
        if active_spec.readme_workspace:
            readme_table = tomlkit.inline_table()
            readme_table.update({"workspace": True})
            package_table.add("readme", readme_table)

        document = tomlkit.document()
        document["package"] = package_table
        manifest.write_text(tomlkit.dumps(document), encoding="utf-8")

        return WorkspaceCrate(
            name=name,
            version="0.1.0",
            manifest_path=manifest,
            root_path=crate_root,
            publish=active_spec.publish,
            readme_is_workspace=active_spec.readme_workspace,
            dependencies=active_spec.dependencies,
        )

    return _make_crate


@pytest.fixture
def make_workspace(
    make_crate: _CrateFactory,
) -> _WorkspaceFactory:
    """Return a factory that assembles workspace graphs for tests.

    Parameters
    ----------
    make_crate : _CrateFactory
        Factory fixture used to materialise the crates within each graph.

    Returns
    -------
    _WorkspaceFactory
        A factory that builds workspace graphs from crates.

    Examples
    --------
    >>> def test_workspace_has_crate(make_workspace, tmp_path):  # doctest: +SKIP
    ...     workspace = make_workspace(tmp_path)
    ...     assert workspace.crates
    """

    def _make_workspace(root: Path, *crates: WorkspaceCrate) -> WorkspaceGraph:
        """Return a WorkspaceGraph of the crates, defaulting to one alpha crate."""
        if not crates:
            crates = (make_crate(root, "alpha"),)
        return WorkspaceGraph(workspace_root=root, crates=tuple(crates))

    return _make_workspace


@pytest.fixture
def publish_fixtures(
    request: pytest.FixtureRequest, publish_options: publish.PublishOptions
) -> PublishFixtures:
    """Return the composite publish fixtures used across unit suites.

    Parameters
    ----------
    request : pytest.FixtureRequest
        Fixture request used to resolve the component fixtures lazily.
    publish_options : publish.PublishOptions
        Publish options bundled into the composite fixtures.

    Returns
    -------
    PublishFixtures
        The assembled publish fixtures.

    Examples
    --------
    >>> def test_uses_composite(publish_fixtures):  # doctest: +SKIP
    ...     crate = publish_fixtures.make_crate(publish_fixtures.tmp_path, "alpha")
    ...     assert crate.name == "alpha"
    """
    tmp_path: Path = request.getfixturevalue("tmp_path")
    make_crate = request.getfixturevalue("make_crate")
    make_workspace = request.getfixturevalue("make_workspace")
    make_config = request.getfixturevalue("make_config")
    make_dependency = request.getfixturevalue("make_dependency")
    return PublishFixtures(
        tmp_path=tmp_path,
        make_crate=make_crate,
        make_workspace=make_workspace,
        make_config=make_config,
        make_dependency=make_dependency,
        publish_options=publish_options,
    )


@pytest.fixture
def planning_fixtures(publish_fixtures: PublishFixtures) -> PlanningFixtures:
    """Expose the composite fixtures under the planning-specific alias."""
    return publish_fixtures


@pytest.fixture
def preparation_fixtures(publish_fixtures: PublishFixtures) -> PreparationFixtures:
    """Expose the composite fixtures under the staging-specific alias."""
    return publish_fixtures


@pytest.fixture
def make_dependency() -> cabc.Callable[[str], WorkspaceDependency]:
    """Return a factory for workspace dependency records.

    Returns
    -------
    Callable[[str], WorkspaceDependency]
        A factory that builds dependency records by name.

    Examples
    --------
    >>> def test_dependency_name_roundtrips(make_dependency):  # doctest: +SKIP
    ...     dependency = make_dependency("core")
    ...     assert dependency.name == "core"
    """

    def _make_dependency(name: str) -> WorkspaceDependency:
        """Return a WorkspaceDependency named name with a derived package ID."""
        return WorkspaceDependency(
            package_id=f"{name}-id",
            name=name,
            manifest_name=name,
            kind=None,
        )

    return _make_dependency


@pytest.fixture
def staging_root(tmp_path: Path) -> Path:
    """Provide a staging directory that sits alongside the workspace root.

    Parameters
    ----------
    tmp_path : Path
        Pytest temporary directory whose sibling is used for staging.

    Returns
    -------
    Path
        The staging directory path.

    Examples
    --------
    >>> def test_staging_is_sibling(staging_root, tmp_path):  # doctest: +SKIP
    ...     assert staging_root.parent == tmp_path.parent
    """
    return tmp_path.parent / f"{tmp_path.name}-staging"


@pytest.fixture
def publish_options(staging_root: Path) -> publish.PublishOptions:
    """Return publish options that stage outside the workspace root.

    Parameters
    ----------
    staging_root : Path
        Directory outside the workspace root used as the build directory.

    Returns
    -------
    publish.PublishOptions
        Publish options configured with the staging directory.

    Examples
    --------
    >>> def test_build_dir_is_staging_root(  # doctest: +SKIP
    ...     publish_options, staging_root
    ... ):
    ...     assert publish_options.build_directory == staging_root
    """
    return publish.PublishOptions(build_directory=staging_root)


@pytest.fixture
def prepare_workspace_fixtures(
    publish_fixtures: PublishFixtures,
) -> PrepareWorkspaceFixtures:
    """Pre-assemble fixtures for prepare-workspace integration tests."""
    return publish_fixtures
# weave: run 'weave explain tests/unit/conftest.py' for per-hunk detail, 'weave check' to verify your resolution
