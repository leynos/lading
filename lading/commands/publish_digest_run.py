"""Load digest expectations and assemble the checked publication verifier."""

import collections.abc as cabc
import contextlib
import dataclasses as dc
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
from lading.commands.publish_registry_telemetry import FetchTelemetry
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.commands.publish_plan import PublishPlan
    from lading.utils.secret_scope import SecretScope


@dc.dataclass(frozen=True, slots=True)
class DigestCheckContext:
    """Workspace and command dependencies for digest verification."""

    workspace_root: pathlib.Path
    redact: cabc.Callable[[str], str]
    environment: CargoEnvironment | None
    fetch: publish_registry.PublishedDigestFetcher | None


def digest_checks(
    digest_path: pathlib.Path | None,
    plan_for: cabc.Callable[[], PublishPlan],
    context: DigestCheckContext,
) -> ArchiveVerifier | None:
    """Validate the digests and registry before the pre-flight, if they are used.

    Returns
    -------
    ArchiveVerifier | None
        The verifier when digests are expected, otherwise ``None``.
    """
    # Read before the pre-flight, which builds the workspace: a typo in the
    # digest file should cost seconds, not a verify build.
    environment = context.environment
    if digest_path is None or environment is None:
        return None
    expected = publish_digest_files.load_expected_digests(
        context.workspace_root / digest_path, redact=context.redact
    )
    recheck_plan(plan_for(), expected, environment)
    fetch = context.fetch
    if fetch is None:
        fetch = functools.partial(
            publish_registry.fetch_crates_io_digest, observe=FetchTelemetry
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
        ``None`` when digests are not expected.
    """
    if digest_path is None or environment is None:
        return contextlib.nullcontext()
    return use_secrets(environment.secrets, parent=parent)
