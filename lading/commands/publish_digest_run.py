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
    publish_digest_registry,
    publish_digests,
    publish_registry,
)
from lading.commands.publish_archive_check import ArchiveVerifier, create_verifier
from lading.commands.publish_registry_telemetry import FetchTelemetry
from lading.utils import metrics
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_options import PublishOptions
    from lading.commands.publish_plan import PublishPlan
    from lading.utils.secret_scope import SecretScope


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
    publish_digests.require_crates_io_crates(plan)


def check_recording_plan(plan: PublishPlan, environment: CargoEnvironment) -> None:
    """Require a plan whose digests a later checked publish could accept."""
    option = "--record-digests"
    publish_digest_registry.require_checkout_registries(
        plan, environment, option=option
    )
    publish_digests.require_crates_io_crates(plan, option=option)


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
        option="--record-digests" if options.record_digests else "--expect-digests",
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
