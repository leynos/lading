"""Point staged manifests at the README each crate adopted.

``lading bump`` copies the workspace README into every crate that sets
``readme.workspace = true`` and rewrites its relative links. Cargo archives
that copy, but ``cargo publish`` sends the registry the README named by the
local manifest, which for an inherited key is still the workspace file.
Publish staging therefore names the adopted copy in the staged manifest. The
working tree keeps the inherited key, so ``lading bump`` can refresh the copy.

Only :mod:`lading.commands.publish` calls this module, and only on a staged
copy. It does not create or rewrite README files; that belongs to
``lading bump``.
"""

import collections.abc as cabc
import logging
import stat
import typing as typ

from lading.commands.publish_manifest import (
    PublishPreparationError,
    _load_manifest_document,
    _write_manifest_document,
)
from lading.commands.publish_staging_tree import resolve_staged_crate_root

if typ.TYPE_CHECKING:
    from pathlib import Path

    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

LOGGER = logging.getLogger(__name__)

_ADOPTED_README = "README.md"


def point_at_adopted_readmes(plan: PublishPlan, staging_root: Path) -> tuple[str, ...]:
    """Rewrite each adopting crate's staged ``readme`` to its adopted copy.

    Parameters
    ----------
    plan : PublishPlan
        The publication whose publishable crates are about to be packaged.
    staging_root : Path
        Root of the staged workspace copy. Nothing outside it is written.

    Returns
    -------
    tuple[str, ...]
        The names of the crates whose staged manifest was rewritten. A crate
        whose staged manifest no longer inherits the README, because the
        pre-flight changed it after ``plan`` was made, is left alone.

    Notes
    -----
    A :class:`PublishPreparationError` propagates when an adopting crate has no
    adopted ``README.md``, or that file or its staged manifest cannot be
    inspected, read, written, or kept inside the staged copy.
    """
    return tuple(
        crate.name
        for crate in plan.publishable
        if crate.readme_is_workspace
        and _point_at_adopted_readme(crate, plan, staging_root)
    )


def requires_allow_dirty(staging_root: Path, rewritten: cabc.Collection[str]) -> bool:
    """Report whether Cargo would refuse the rewritten staged copy as dirty.

    A staged copy that kept ``.git`` shows each rewrite as an uncommitted
    change. The source tree has already passed lading's own clean-tree check,
    where one was requested, so Cargo's check can only report lading's edit.

    Parameters
    ----------
    staging_root : Path
        Root of the staged workspace copy, which holds ``.git`` only when
        ``publish.stage_exclude`` kept it.
    rewritten : collections.abc.Collection[str]
        Names of the crates whose staged manifest was rewritten.

    Returns
    -------
    bool
        ``True`` when a manifest was rewritten inside a Git checkout.
    """
    return bool(rewritten) and (staging_root / ".git").exists()


def _point_at_adopted_readme(
    crate: WorkspaceCrate, plan: PublishPlan, staging_root: Path
) -> bool:
    """Name the adopted README in one staged manifest that still inherits it."""
    crate_root = resolve_staged_crate_root(crate, plan, staging_root)
    manifest_path = crate_root / "Cargo.toml"
    # ``preserve_symlinks`` can leave a link in the copy that leads back to the
    # working tree, which staging must never modify.
    if not manifest_path.resolve().is_relative_to(staging_root.resolve()):
        message = (
            f"Cannot rewrite the README path for crate {crate.name!r}: "
            f"{manifest_path} resolves outside the staged workspace"
        )
        raise PublishPreparationError(message)
    document = _load_manifest_document(manifest_path)
    package = document.get("package")
    if not isinstance(package, cabc.MutableMapping):
        message = f"Staged manifest has no [package] table: {manifest_path}"
        raise PublishPreparationError(message)
    if not _inherits_readme(package.get("readme")):
        LOGGER.info(
            "Staged manifest for crate %s no longer inherits the README; keeping it",
            crate.name,
        )
        return False
    _require_adopted_readme(crate, crate_root)
    package["readme"] = _ADOPTED_README
    _write_manifest_document(manifest_path, document)
    LOGGER.info(
        "Staged manifest for crate %s now names its adopted %s",
        crate.name,
        _ADOPTED_README,
    )
    return True


def _inherits_readme(value: object) -> bool:
    """Report whether a ``package.readme`` value inherits the workspace's."""
    return isinstance(value, cabc.Mapping) and value.get("workspace") is True


def _require_adopted_readme(crate: WorkspaceCrate, crate_root: Path) -> None:
    """Refuse staging unless the adopted README is a file that can be seen."""
    readme = crate_root / _ADOPTED_README
    try:
        is_file = stat.S_ISREG(readme.stat().st_mode)
    except FileNotFoundError:
        is_file = False
    except OSError as exc:
        message = f"Cannot inspect the adopted README for crate {crate.name!r}: {exc}"
        raise PublishPreparationError(message) from exc
    if not is_file:
        message = (
            f"Crate {crate.name!r} sets readme.workspace = true but has no "
            f"adopted {_ADOPTED_README} in {crate.root_path}. Run `lading bump` "
            "to adopt the workspace README, commit the copy, and check that "
            "publish.stage_exclude does not omit it."
        )
        raise PublishPreparationError(message)
