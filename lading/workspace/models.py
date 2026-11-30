"""Workspace graph models and builders for :mod:`lading`."""

import collections.abc as cabc
import dataclasses as dc
import heapq
import typing as typ
from collections import defaultdict
from pathlib import Path

import msgspec

from lading.exceptions import LadingError

WORKSPACE_ROOT_MISSING_MSG = "cargo metadata missing 'workspace_root'"

ALLOWED_DEP_KINDS: typ.Final[set[str]] = {"normal", "dev", "build"}
ORDER_DEPENDENCY_KINDS: typ.Final[set[str]] = {"normal", "build"}


def _is_ordering_dependency(
    dependency: WorkspaceDependency,
    crates_by_name: dict[str, WorkspaceCrate],
) -> bool:
    """Return ``True`` when ``dependency`` influences publish ordering."""
    if dependency.name not in crates_by_name:
        return False
    if dependency.kind is None:
        return True
    return dependency.kind in ORDER_DEPENDENCY_KINDS


class WorkspaceModelError(LadingError):
    """Raised when the workspace model cannot be constructed."""


class WorkspaceDependencyCycleError(WorkspaceModelError):
    """Raised when a dependency cycle prevents ordering workspace crates."""

    def __init__(self, cycle_nodes: cabc.Sequence[str]) -> None:
        """Initialise the cycle error with sorted node names."""
        self.cycle_nodes = tuple(sorted(cycle_nodes))
        message = "Workspace dependency graph contains a cycle"
        if self.cycle_nodes:
            joined = ", ".join(self.cycle_nodes)
            message = f"{message}: {joined}"
        super().__init__(message)


class WorkspaceDependency(msgspec.Struct, frozen=True, kw_only=True):
    """Represents a dependency between two workspace crates."""

    package_id: str
    name: str
    manifest_name: str
    kind: typ.Literal["normal", "dev", "build"] | None = None


class WorkspaceCrate(msgspec.Struct, frozen=True, kw_only=True):
    """Represents a single crate discovered in the workspace.

    Attributes
    ----------
    publish_registries : tuple[str, ...]
        Registry names from ``package.publish`` when that manifest setting lists
        registries. An empty tuple means the manifest does not restrict the
        registry, either because the setting is absent or because it is
        ``false``; :attr:`publish` distinguishes those two cases. The names are
        retained so publish-time checks can predict which registries a live
        publish will target without re-reading every manifest.
    """

    name: str
    version: str
    manifest_path: Path
    root_path: Path
    publish: bool
    readme_is_workspace: bool
    dependencies: tuple[WorkspaceDependency, ...]
    publish_registries: tuple[str, ...] = ()


class WorkspaceGraph(msgspec.Struct, frozen=True, kw_only=True):
    """Represents the crates and relationships for a workspace."""

    workspace_root: Path
    crates: tuple[WorkspaceCrate, ...]

    def _build_dependency_graph(
        self,
        crates_by_name: dict[str, WorkspaceCrate],
    ) -> dict[str, tuple[str, ...]]:
        """Build a dependency map for workspace crates."""
        dependency_map: dict[str, tuple[str, ...]] = {}
        for crate in crates_by_name.values():
            dependency_names = tuple(
                sorted({
                    dependency.name
                    for dependency in crate.dependencies
                    if _is_ordering_dependency(dependency, crates_by_name)
                })
            )
            dependency_map[crate.name] = dependency_names
        return dependency_map

    def _initialize_topological_structures(
        self,
        dependency_map: dict[str, tuple[str, ...]],
    ) -> tuple[dict[str, int], defaultdict[str, set[str]]]:
        """Initialise incoming counts and dependents for topological sort."""
        incoming_counts: dict[str, int] = {}
        dependents: defaultdict[str, set[str]] = defaultdict(set)
        for name, dependencies in dependency_map.items():
            incoming_counts[name] = len(dependencies)
            for dependency_name in dependencies:
                dependents[dependency_name].add(name)
        for name in dependency_map:
            dependents.setdefault(name, set())
        return incoming_counts, dependents

    def _perform_kahn_sort(
        self,
        incoming_counts: dict[str, int],
        dependents: defaultdict[str, set[str]],
    ) -> list[str]:
        """Execute Kahn's algorithm to produce topological ordering."""
        available = [name for name, count in incoming_counts.items() if count == 0]
        heapq.heapify(available)
        ordered_names: list[str] = []

        while available:
            current = heapq.heappop(available)
            ordered_names.append(current)
            for dependent in dependents[current]:
                incoming_counts[dependent] -= 1
                if incoming_counts[dependent] == 0:
                    heapq.heappush(available, dependent)

        return ordered_names

    def _collect_cycle_nodes(
        self,
        crates_by_name: dict[str, WorkspaceCrate],
        ordered_names: list[str],
        incoming_counts: dict[str, int],
    ) -> list[str]:
        """Return crates left unordered by a dependency cycle, dependants included."""
        cycle_nodes = [
            name
            for name, count in incoming_counts.items()
            if count > 0 and name not in ordered_names
        ]
        cycle_nodes.extend(
            name
            for name in crates_by_name
            if name not in ordered_names and name not in cycle_nodes
        )
        return cycle_nodes

    def topologically_sorted_crates(self) -> tuple[WorkspaceCrate, ...]:
        """Return ``self.crates`` ordered so dependencies precede dependents.

        Returns
        -------
        tuple[WorkspaceCrate, ...]
            Crates ordered so each appears after its dependencies.

        Raises
        ------
        WorkspaceDependencyCycleError
            If the dependency graph contains a cycle.

        Examples
        --------
        >>> from pathlib import Path
        >>> crate = WorkspaceCrate(
        ...     name="a",
        ...     version="0.1.0",
        ...     manifest_path=Path("a/Cargo.toml"),
        ...     root_path=Path("a"),
        ...     publish=True,
        ...     readme_is_workspace=False,
        ...     dependencies=(),
        ... )
        >>> graph = WorkspaceGraph(workspace_root=Path("ws"), crates=(crate,))
        >>> [c.name for c in graph.topologically_sorted_crates()]
        ['a']
        """
        crates_by_name = {crate.name: crate for crate in self.crates}
        dependency_map = self._build_dependency_graph(crates_by_name)
        incoming_counts, dependents = self._initialize_topological_structures(
            dependency_map
        )
        ordered_names = self._perform_kahn_sort(incoming_counts, dependents)

        if len(ordered_names) != len(crates_by_name):
            cycle_nodes = self._collect_cycle_nodes(
                crates_by_name,
                ordered_names,
                incoming_counts,
            )
            raise WorkspaceDependencyCycleError(cycle_nodes)

        return tuple(crates_by_name[name] for name in ordered_names)

    @property
    def crates_by_name(self) -> dict[str, WorkspaceCrate]:
        """The name-indexed mapping of workspace crates.

        Returns
        -------
        dict[str, WorkspaceCrate]
            Each crate keyed by its name.

        Examples
        --------
        >>> from pathlib import Path
        >>> crate = WorkspaceCrate(
        ...     name="a",
        ...     version="0.1.0",
        ...     manifest_path=Path("a/Cargo.toml"),
        ...     root_path=Path("a"),
        ...     publish=True,
        ...     readme_is_workspace=False,
        ...     dependencies=(),
        ... )
        >>> graph = WorkspaceGraph(workspace_root=Path("ws"), crates=(crate,))
        >>> sorted(graph.crates_by_name)
        ['a']
        """
        return {crate.name: crate for crate in self.crates}


@dc.dataclass(frozen=True, slots=True)
class WorkspaceIndex:
    """Lookup index used to resolve workspace dependencies."""

    packages: cabc.Mapping[str, cabc.Mapping[str, typ.Any]]
    members_by_name: cabc.Mapping[str, str]


# The workspace-graph builders live in ``graph_build`` (issue #108) and import
# the model types defined above. To keep the model↔builder boundary acyclic,
# ``models`` no longer imports ``graph_build``; the public construction API is
# re-exported from ``lading.workspace`` (see ``__init__``) instead.
__all__ = [
    "WorkspaceCrate",
    "WorkspaceDependency",
    "WorkspaceDependencyCycleError",
    "WorkspaceGraph",
    "WorkspaceIndex",
    "WorkspaceModelError",
]
