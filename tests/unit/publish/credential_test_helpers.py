"""Shared helpers for the live publish credential tests."""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

from msgspec.structs import replace as struct_replace

from lading.commands.publish_credentials import (
    CredentialCheckOptions,
    CredentialCheckReport,
    RegistryCredentialCheck,
    check_publish_credentials,
)

if typ.TYPE_CHECKING:
    from lading.config import LadingConfig
    from lading.workspace import WorkspaceCrate, WorkspaceGraph

from .conftest import make_config, make_crate


@dc.dataclass(frozen=True, slots=True)
class CheckSetup:
    """The files and environment one resolver test wants to observe.

    Attributes
    ----------
    config : str | None
        Cargo configuration file body, written under the workspace root.
    credentials : str | None
        Cargo credentials file body, written under the Cargo home.
    environ : cabc.Mapping[str, str]
        Extra environment entries layered over ``CARGO_HOME``.
    workspace : WorkspaceGraph | None
        Optional graph whose target registries are checked.
    configuration : LadingConfig | None
        Lading configuration; defaults to a plain publish table.
    staging_parent : Path | None
        Directory the staged workspace is created under.
    legacy_credentials : bool
        Write the extensionless ``credentials`` file rather than ``.toml``.
    """

    config: str | None = None
    credentials: str | None = None
    environ: cabc.Mapping[str, str] = dc.field(default_factory=dict)
    workspace: WorkspaceGraph | None = None
    configuration: LadingConfig | None = None
    staging_parent: Path | None = None
    legacy_credentials: bool = False


def write_file(path: Path, content: str) -> Path:
    """Write ``content`` to ``path``, creating its parents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def write_workspace_config(root: Path, content: str, *, legacy: bool = True) -> Path:
    """Write a Cargo configuration file into ``root``'s ``.cargo`` directory."""
    name = "config" if legacy else "config.toml"
    return write_file(root / ".cargo" / name, content)


def write_credentials(cargo_home: Path, content: str, *, legacy: bool = False) -> Path:
    """Write a Cargo credentials file into ``cargo_home``."""
    name = "credentials" if legacy else "credentials.toml"
    return write_file(cargo_home / name, content)


def run_check(
    tmp_path: Path, setup: CheckSetup
) -> tuple[CredentialCheckReport, Path, Path]:
    """Run the resolver against a temporary workspace and Cargo home.

    Unless the case supplies a ``staging_parent``, the workspace sits directly
    under ``tmp_path`` and its staging parent is ``tmp_path``. Bounding the
    search this way keeps configuration discovery from walking into the real
    ancestors of the temporary directory, where a developer's
    ``registry.default`` would change the expected registry.

    Returns
    -------
    tuple[CredentialCheckReport, Path, Path]
        The report, the workspace root, and the Cargo home the check used.
    """
    root = tmp_path / "workspace"
    root.mkdir(parents=True, exist_ok=True)
    cargo_home = tmp_path / "cargo-home"
    cargo_home.mkdir(parents=True, exist_ok=True)
    if setup.config is not None:
        write_workspace_config(root, setup.config)
    if setup.credentials is not None:
        write_credentials(
            cargo_home, setup.credentials, legacy=setup.legacy_credentials
        )
    environment = {"CARGO_HOME": str(cargo_home)}
    environment.update(setup.environ)
    report = check_publish_credentials(
        workspace_root=root,
        configuration=setup.configuration or make_config(),
        workspace=setup.workspace,
        options=CredentialCheckOptions(
            environ=environment,
            staging_parent=setup.staging_parent or tmp_path,
        ),
    )
    return report, root, cargo_home


def crate_with_registries(
    root: Path,
    name: str,
    *,
    publish: bool = True,
    registries: tuple[str, ...] = (),
) -> WorkspaceCrate:
    """Return a workspace crate with registry restrictions for the resolver."""
    return struct_replace(
        make_crate(root, name, publish_flag=publish),
        publish_registries=registries,
    )


def single_check(report: CredentialCheckReport) -> RegistryCredentialCheck:
    """Return the report's only check, asserting there is exactly one."""
    if len(report.checks) != 1:
        message = f"expected exactly one registry check, got {len(report.checks)}"
        raise AssertionError(message)
    return report.checks[0]


def source_states(
    check: RegistryCredentialCheck,
) -> dict[str, object]:
    """Index checked sources by identifier for concise assertions."""
    return {source.identifier: source.state for source in check.checked_sources}
