"""Configuration, workspace, and logging builders for provenance tests.

These build the non-repository half of a provenance test: the configuration
that enables the check, the workspace whose crates carry versions, and the
helpers that run the policy against them. The repository double lives in
:mod:`tests.unit.publish.provenance_doubles`.
"""

import collections.abc as cabc
import typing as typ
from pathlib import Path

from lading import config as config_module
from lading.commands import (
    publish_provenance,
    publish_provenance_manifest,
)
from lading.workspace import WorkspaceCrate, WorkspaceGraph

from .provenance_doubles import HEAD_OID, RELEASE_TAG, ProvenanceRepositoryDouble

if typ.TYPE_CHECKING:
    import pytest

__all__ = [
    "HEAD_OID",
    "RELEASE_TAG",
    "logged_messages",
    "make_provenance_config",
    "make_provenance_crate",
    "make_provenance_workspace",
    "run_crate_version_check",
    "run_provenance_check",
    "write_workspace_manifest",
]


def make_provenance_config(
    *,
    tag_pattern: str = "v{version}",
    remote: str = "origin",
    exclude: tuple[str, ...] = (),
) -> config_module.LadingConfig:
    """Return a configuration with the supplied provenance settings.

    Parameters
    ----------
    tag_pattern : str
        Template used to render the release tag.
    remote : str
        Remote name the check must prove.
    exclude : tuple[str, ...]
        Names configured in ``publish.exclude``.

    Returns
    -------
    config_module.LadingConfig
        A configuration whose provenance check is enabled, so a test that
        calls the policy directly is not silently disabled.
    """
    return config_module.LadingConfig(
        publish=config_module.PublishConfig(
            strip_patches="all",
            exclude=exclude,
            provenance=config_module.ProvenanceConfig(
                require_tag=True, tag_pattern=tag_pattern, remote=remote
            ),
        )
    )


def make_provenance_crate(
    root: Path, name: str, version: str = "0.1.0", *, publish: bool = True
) -> WorkspaceCrate:
    """Return a workspace crate under ``root`` carrying ``version``.

    The crate directory and a minimal ``Cargo.toml`` are created on disk, so
    the path is usable by tests that read manifests.

    Parameters
    ----------
    root : Path
        Workspace root that receives the crate directory.
    name : str
        Crate name and directory name.
    version : str
        Version recorded in the manifest and on the returned crate.
    publish : bool
        Value of the manifest's ``publish`` eligibility.

    Returns
    -------
    WorkspaceCrate
        The crate whose ``version`` is ``version``.
    """
    crate_root = root / name
    crate_root.mkdir(parents=True, exist_ok=True)
    manifest = crate_root / "Cargo.toml"
    publish_line = "" if publish else "publish = false\n"
    manifest.write_text(
        f'[package]\nname = "{name}"\nversion = "{version}"\n{publish_line}',
        encoding="utf-8",
    )
    return WorkspaceCrate(
        name=name,
        version=version,
        manifest_path=manifest,
        root_path=crate_root,
        publish=publish,
        readme_is_workspace=False,
        dependencies=(),
    )


def make_provenance_workspace(
    root: Path, crates: cabc.Sequence[WorkspaceCrate] | None = None
) -> WorkspaceGraph:
    """Return a workspace graph for ``crates`` rooted at ``root``.

    Parameters
    ----------
    root : Path
        Workspace root recorded on the graph.
    crates : cabc.Sequence[WorkspaceCrate] | None
        Members to record. :data:`None` supplies one ``alpha`` crate at the
        default release version, so a test that only cares about the tag side
        has a matching crate; an empty sequence stays an empty workspace.

    Returns
    -------
    WorkspaceGraph
        A graph holding exactly the supplied or defaulted crates.
    """
    members = (make_provenance_crate(root, "alpha"),) if crates is None else crates
    return WorkspaceGraph(workspace_root=root, crates=tuple(members))


def write_workspace_manifest(root: Path, content: str) -> None:
    """Write ``content`` as the workspace root manifest.

    Parameters
    ----------
    root : Path
        Directory that receives ``Cargo.toml``. It must already exist.
    content : str
        Complete manifest text. Any previous manifest at that path is replaced.
    """
    (root / publish_provenance_manifest.MANIFEST_FILENAME).write_text(
        content, encoding="utf-8"
    )


def run_provenance_check(
    root: Path,
    repository: ProvenanceRepositoryDouble,
    *,
    configuration: config_module.LadingConfig | None = None,
) -> publish_provenance.VerifiedRelease:
    """Run the tag-side policy against a manifest declaring the release version.

    The root ``Cargo.toml`` is overwritten with
    ``[workspace.package] version = "0.1.0"`` before the policy runs.

    Parameters
    ----------
    root : Path
        Workspace root whose manifest is written and which the policy verifies.
    repository : ProvenanceRepositoryDouble
        Port answering the Git evidence.
    configuration : config_module.LadingConfig | None
        Configuration to verify with; the default enables the check and leaves
        the tag pattern and remote at their defaults.

    Returns
    -------
    publish_provenance.VerifiedRelease
        The version, tag, and commit the check proved.
    """
    write_workspace_manifest(root, '[workspace.package]\nversion = "0.1.0"\n')
    return publish_provenance.verify_release_provenance(
        root,
        configuration if configuration is not None else make_provenance_config(),
        version_source=publish_provenance_manifest.CargoManifestVersionSource(root),
        repository=repository,
    )


def run_crate_version_check(
    root: Path,
    *,
    configuration: config_module.LadingConfig | None = None,
    crates: tuple[WorkspaceCrate, ...] | None = None,
    version: str = "0.1.0",
) -> None:
    """Run the advisory crate-version check over a stub workspace.

    Parameters
    ----------
    root : Path
        Workspace root the stub graph is recorded against.
    configuration : config_module.LadingConfig | None
        Configuration supplying ``publish.exclude``; the default excludes
        nothing.
    crates : tuple[WorkspaceCrate, ...] | None
        Workspace members; the default supplies one crate at ``0.1.0``.
    version : str
        Release version to compare the crates against.
    """
    workspace = make_provenance_workspace(root, crates)
    publish_provenance.verify_crate_versions(
        workspace,
        configuration if configuration is not None else make_provenance_config(),
        version,
    )


def logged_messages(caplog: pytest.LogCaptureFixture) -> str:
    """Return every captured log record rendered as one string.

    Parameters
    ----------
    caplog : pytest.LogCaptureFixture
        Fixture whose records are rendered.

    Returns
    -------
    str
        The records' formatted messages joined by ``" | "``.
    """
    return " | ".join(record.getMessage() for record in caplog.records)
