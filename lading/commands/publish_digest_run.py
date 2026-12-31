"""Assemble the verifier and redaction scope for checked publication.

The coordinator supplies parsed expectations and an explicit plan.
Check the plan and registry, select the archive fetch adapter and its
telemetry, and reuse the plan checks after pre-flight discovery.
"""

import contextlib
import functools
import pathlib
import typing as typ

from lading.commands import (
    publish_digest_files,
    publish_digest_registry,
    publish_digests,
    publish_registry,
)
from lading.commands.publish_archive_check import ArchiveVerifier, create_verifier
from lading.commands.publish_digest_mode import DigestMode
from lading.commands.publish_errors import ExpectedDigestsError
from lading.commands.publish_registry_telemetry import FetchTelemetry
from lading.utils import metrics
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_options import PublishOptions
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_planning import PublicationPlanning
    from lading.utils.secret_scope import SecretScope
    from lading.workspace import WorkspaceGraph


def require_crates_io_crates(
    plan: PublishPlan, *, mode: DigestMode = DigestMode.CHECKING
) -> None:
    """Refuse a plan holding a crate whose manifest cannot publish to crates.io.

    Parameters
    ----------
    plan : PublishPlan
        The publication plan.
    mode : DigestMode
        What the refused run was doing.

    Raises
    ------
    ExpectedDigestsError
        Naming each such crate and the registries its manifest allows.
    """
    elsewhere = publish_digests.crates_limited_elsewhere(plan)
    if elsewhere:
        named = ", ".join(
            f"{name} (publish = {list(registries)})" for name, registries in elsewhere
        )
        message = (
            f"{mode.flag} supports crates.io only, but these crates are "
            f"limited to other registries: {named}"
        )
        raise ExpectedDigestsError(message)


def check_and_create_verifier(
    plan: PublishPlan,
    expected: publish_digests.ExpectedDigests,
    environment: CargoEnvironment,
    fetch: publish_registry.PublishedDigestFetcher | None,
) -> ArchiveVerifier:
    """Check the initial plan and assemble its archive verifier."""
    recheck_plan(plan, expected, environment)
    if fetch is None:
        observe = functools.partial(FetchTelemetry, increment=metrics.increment_counter)
        fetch = functools.partial(
            publish_registry.fetch_crates_io_digest, observe=observe
        )
    return create_verifier(expected, fetch)


def recheck_plan(
    plan: PublishPlan,
    expected: publish_digests.ExpectedDigests,
    environment: CargoEnvironment,
) -> None:
    """Require the planned crates to match the recorded identities and registry."""
    publish_digest_registry.require_checkout_registries(plan, environment)
    publish_digests.validate_against_plan(expected, plan)
    require_crates_io_crates(plan)


def check_recording_plan(plan: PublishPlan, environment: CargoEnvironment) -> None:
    """Require a plan whose digests a later checked publish could accept."""
    mode = DigestMode.RECORDING
    publish_digest_registry.require_checkout_registries(plan, environment, mode=mode)
    require_crates_io_crates(plan, mode=mode)


def begin_digest_run(
    options: PublishOptions,
    planning: PublicationPlanning,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> tuple[ArchiveVerifier | None, WorkspaceGraph | None]:
    """Read expectations first, then validate them against the initial plan.

    A recording run has no expectations, but refuses an unsupported registry
    just as early.

    Returns
    -------
    tuple[ArchiveVerifier | None, WorkspaceGraph | None]
        The verifier for a checked run and the graph discovered, if any.
    """
    path, environment = options.digest_path, options.cargo_environment
    if path is None or environment is None:
        return None, None
    if options.record_digests is not None:
        graph = options.workspace or planning.discover_workspace()
        check_recording_plan(planning.plan_from(graph), environment)
        return None, graph
    expected = publish_digest_files.load_expected_digests(
        planning.workspace_root / path, redact=redact
    )
    graph = options.workspace or planning.discover_workspace()
    plan = planning.plan_from(graph)
    verifier = check_and_create_verifier(
        plan, expected, environment, options.published_digest_fetcher
    )
    return verifier, graph


def recheck_digest_run(
    options: PublishOptions, plan: PublishPlan, verifier: ArchiveVerifier | None
) -> None:
    """Repeat the plan checks on the graph discovered after the pre-flight."""
    environment = options.cargo_environment
    if environment is None:
        return
    if verifier is not None:
        recheck_plan(plan, verifier.expected, environment)
    if options.record_digests is not None:
        check_recording_plan(plan, environment)


def refuse_staged_defaults(
    options: PublishOptions, plan: PublishPlan, staging_root: pathlib.Path
) -> None:
    """Repeat the registry guard from the staged paths for a digest run."""
    if options.digest_path is None or options.cargo_environment is None:
        return
    publish_digest_registry.refuse_staged_defaults(
        plan,
        staging_root,
        options.cargo_environment,
        mode=(DigestMode.RECORDING if options.record_digests else DigestMode.CHECKING),
    )


def publication_scope(
    digest_path: pathlib.Path | None,
    environment: CargoEnvironment | None,
    *,
    parent: SecretScope | None,
) -> contextlib.AbstractContextManager[SecretScope | None]:
    """Hide the caller's registry tokens from shown messages for a digest run.

    Returns
    -------
    AbstractContextManager[SecretScope | None]
        :func:`~lading.utils.secret_scope.use_secrets` for the known secrets,
        yielding the scope the run's runners extend, or a no-op yielding
        ``None`` when digests are neither recorded nor expected.
    """
    if digest_path is None or environment is None:
        return contextlib.nullcontext()
    return use_secrets(environment.secrets, parent=parent)
