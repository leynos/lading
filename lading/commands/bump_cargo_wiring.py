"""Bind bump's discovery and lockfile work to one confined Cargo session.

The bump command reaches Cargo through two inputs: the workspace discovery
runner and the lockfile repository. Both must observe the same confined
environment and the approved configuration, so this module owns the small
decisions that bind them to a session. It recognizes the built-in adapter by its
exact type, because a caller-supplied subclass may override ``plan_lockfiles``
with its own release rule, and treating it as the built-in adapter would
silently drop that rule.

Examples
--------
>>> from lading.commands.bump import BumpOptions
>>> base_runner(BumpOptions()) is None
True
"""

import typing as typ

from lading.commands import bump_lockfiles

if typ.TYPE_CHECKING:  # pragma: no cover - typing aid only
    from lading.commands.bump import BumpOptions
    from lading.commands.bump_cargo_session import CargoSession
    from lading.commands.bump_cargo_trust import CargoTrustSnapshot as TrustSnapshot
    from lading.config import LadingConfig
    from lading.runtime import CommandRunner
    from lading.workspace import WorkspaceGraph

__all__ = ["base_runner", "compose_base_options", "session_repository"]


def compose_base_options(
    options: BumpOptions,
    configuration: LadingConfig,
    workspace: WorkspaceGraph,
    cargo_binding: tuple[CargoSession | None, TrustSnapshot | None],
) -> BumpOptions:
    """Return the fully resolved options the pipeline stages consume.

    Parameters
    ----------
    options : BumpOptions
        The caller's request.
    configuration : LadingConfig
        The loaded configuration.
    workspace : WorkspaceGraph
        The discovered or injected workspace.
    cargo_binding : tuple[CargoSession | None, TrustSnapshot | None]
        The ``(session, trust)`` pair used to rebind the built-in lockfile
        repository.

    Returns
    -------
    BumpOptions
        Options with the resolved lockfile repository and rebuild flag.
    """
    from lading.commands.bump import BumpOptions as _BumpOptions

    session, trust = cargo_binding
    rebuild_lockfiles = _resolve_rebuild_lockfiles(options, configuration)
    return _BumpOptions(
        dry_run=options.dry_run,
        diff=options.diff,
        rebuild_lockfiles=rebuild_lockfiles,
        configuration=configuration,
        workspace=workspace,
        lockfile_repository=session_repository(options, session, trust),
        dependency_sections=options.dependency_sections,
        include_workspace_sections=options.include_workspace_sections,
        trust_workspace_cargo_config=options.trust_workspace_cargo_config,
    )


def _resolve_rebuild_lockfiles(
    options: BumpOptions,
    configuration: LadingConfig,
) -> bool:
    """Return the run's lockfile-rebuild flag, honouring the explicit override.

    Returns
    -------
    bool
        The resolved flag.
    """
    if options.rebuild_lockfiles is not None:
        return options.rebuild_lockfiles
    return configuration.bump.rebuild_lockfiles


def base_runner(options: BumpOptions) -> CommandRunner | None:
    """Return the caller's selected runner for the session to wrap, or ``None``.

    The CLI threads its selected runner through the built-in Cargo lockfile
    adapter rather than a raw runner field on ``BumpOptions``, so a programmatic
    caller that supplies a non-Cargo repository keeps the default adapter.

    Returns
    -------
    CommandRunner | None
        The runner to wrap, or ``None`` for the production adapter.
    """
    configured = options.lockfile_repository
    adapter = bump_lockfiles.CargoLockfileRepository
    return configured.runner if type(configured) is adapter else None


def session_repository(
    options: BumpOptions,
    session: CargoSession | None,
    trust: TrustSnapshot | None,
) -> bump_lockfiles.LockfileRepository | None:
    """Return the lockfile repository bound to ``session``.

    A caller-supplied repository, including a subclass of the built-in adapter,
    is trusted programmatic code and is returned unchanged. Only the exact
    built-in adapter, and the ``None`` default, are rebound so that planning and
    regeneration observe the same confined environment and the approved
    configuration rather than rediscovering ambient files. With no session, the
    configured repository (or ``None``) is returned unchanged.

    Returns
    -------
    bump_lockfiles.LockfileRepository | None
        The session-bound repository, the caller's repository, or ``None``.
    """
    configured = options.lockfile_repository
    adapter = bump_lockfiles.CargoLockfileRepository
    if configured is not None and type(configured) is not adapter:
        return configured
    if session is None:
        return configured
    return adapter(runner=session.runner, trust=trust, environ=session.environ)
