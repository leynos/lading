"""Publish-order resolution for the publication plan.

:func:`lading.commands.publish_plan.plan_publication` needs one ordered tuple
of publishable crates. An explicit ``publish.order`` wins, but it must name
exactly the publishable set, once each; otherwise the workspace dependency
graph decides, and a cycle is a planning failure. This module owns both routes
and the validation that makes the explicit route trustworthy, leaving the plan
module to compose categorisation, ordering, and rendering.

Examples
--------
>>> from lading.commands.publish_plan_order import resolve_configured_order
>>> resolve_configured_order({}, [])
()
"""

import collections.abc as cabc
import typing as typ

from lading.commands.publish_plan_errors import PublishPlanError
from lading.workspace import WorkspaceDependencyCycleError

if typ.TYPE_CHECKING:  # pragma: no cover - typing helper
    from lading.workspace import WorkspaceCrate, WorkspaceGraph


def _process_order_and_collect_errors(
    configured_order: cabc.Sequence[str],
    publishable_by_name: dict[str, WorkspaceCrate],
) -> tuple[list[WorkspaceCrate], set[str], set[str], list[str]]:
    """Collect ordering results and validation state for ``configured_order``."""
    ordered_crates: list[WorkspaceCrate] = []
    seen: set[str] = set()
    duplicates: set[str] = set()
    unknown_names: list[str] = []

    for crate_name in configured_order:
        crate = publishable_by_name.get(crate_name)
        if crate is None:
            unknown_names.append(crate_name)
            continue
        if crate_name in seen:
            duplicates.add(crate_name)
        else:
            ordered_crates.append(crate)
            seen.add(crate_name)

    return ordered_crates, seen, duplicates, unknown_names


def _build_order_validation_messages(
    duplicates: cabc.Set[str],
    unknown: cabc.Sequence[str],
    missing: cabc.Sequence[str],
) -> list[str]:
    """Render validation failure messages for publish order problems."""
    messages: list[str] = []
    if duplicates:
        duplicate_list = ", ".join(sorted(duplicates))
        messages.append(f"Duplicate publish.order entries: {duplicate_list}")
    if unknown:
        unknown_list = ", ".join(sorted(unknown))
        messages.append(
            "publish.order references crates outside the publishable set: "
            f"{unknown_list}"
        )
    if missing:
        missing_list = ", ".join(missing)
        messages.append(f"publish.order omits publishable crate(s): {missing_list}")
    return messages


def resolve_configured_order(
    publishable_by_name: dict[str, WorkspaceCrate],
    configured_order: cabc.Sequence[str],
) -> tuple[WorkspaceCrate, ...]:
    """Validate and return crates ordered according to configuration.

    Parameters
    ----------
    publishable_by_name : dict[str, WorkspaceCrate]
        Publishable crates keyed by name; the explicit order must name exactly
        these crates, once each.
    configured_order : cabc.Sequence[str]
        The ``publish.order`` entries as configured.

    Returns
    -------
    tuple[WorkspaceCrate, ...]
        The publishable crates in the configured order.

    Raises
    ------
    PublishPlanError
        If ``configured_order`` repeats a crate, names a crate outside the
        publishable set, or omits a publishable crate.

    Examples
    --------
    >>> resolve_configured_order({}, [])
    ()
    """
    publishable_names = set(publishable_by_name)
    (
        ordered_publishable_list,
        seen_names,
        duplicates,
        unknown,
    ) = _process_order_and_collect_errors(
        configured_order,
        publishable_by_name,
    )
    missing = sorted(name for name in publishable_names if name not in seen_names)
    messages = _build_order_validation_messages(duplicates, unknown, missing)
    if messages:
        raise PublishPlanError("; ".join(messages))
    return tuple(ordered_publishable_list)


def resolve_topological_order(
    workspace: WorkspaceGraph, publishable_names: set[str]
) -> tuple[WorkspaceCrate, ...]:
    """Return publishable crates ordered by workspace dependencies.

    Parameters
    ----------
    workspace : WorkspaceGraph
        The discovered workspace graph, restricted to ``publishable_names``
        before it is sorted.
    publishable_names : set[str]
        Names of the crates to include in the ordering.

    Returns
    -------
    tuple[WorkspaceCrate, ...]
        The selected crates in dependency order, dependencies first.

    Raises
    ------
    PublishPlanError
        If the selected crates form a dependency cycle.

    Examples
    --------
    >>> resolve_topological_order(workspace, {"core"})  # doctest: +SKIP
    (WorkspaceCrate(...),)
    """
    try:
        publishable_crates = tuple(
            crate for crate in workspace.crates if crate.name in publishable_names
        )
        subgraph = workspace.__class__(
            workspace_root=workspace.workspace_root,
            crates=publishable_crates,
        )
        return subgraph.topologically_sorted_crates()
    except WorkspaceDependencyCycleError as exc:
        cycle_list = ", ".join(exc.cycle_nodes)
        message = "Cannot determine publish order due to dependency cycle"
        if cycle_list:
            message = f"{message} involving: {cycle_list}"
        raise PublishPlanError(message) from exc


__all__ = [
    "resolve_configured_order",
    "resolve_topological_order",
]
