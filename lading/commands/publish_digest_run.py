"""Digest-related steps of the ``lading publish`` workflow.

``--expect-digests`` adds work around the main publish sequence: choosing a
runner that hides registry credentials, validating the digest file and the
registry before the pre-flight, and refusing an alternate default registry at
the staged paths. They live here so :mod:`lading.commands.publish` stays the
readable outline of the run, and so this module can be tested apart from it.
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import functools
import typing as typ

from lading.commands import (
    publish_digest_config,
    publish_digest_files,
    publish_digests,
    publish_execution,
)
from lading.commands.publish_archive_check import ArchiveVerifier, create_verifier
from lading.commands.publish_cargo_config_files import configured_registry_defaults
from lading.commands.publish_execution import redacting_invoke
from lading.commands.publish_registry import fetch_crates_io_digest
from lading.commands.publish_registry_telemetry import FetchTelemetry
from lading.commands.publish_staging_tree import resolve_staged_crate_root
from lading.commands.publish_staging_types import format_preparation_summary
from lading.runtime.redacting_runner import redacting_runner
from lading.utils.secret_scope import SecretScope, use_secrets

if typ.TYPE_CHECKING:
    import pathlib

    from lading.commands.publish import PublishOptions
    from lading.commands.publish_plan import PublishPlan
    from lading.commands.publish_staging import StagedWorkspace
    from lading.runtime import CommandRunner


def discovery_runner(
    options: PublishOptions, scope: SecretScope | None
) -> CommandRunner | None:
    """Return the runner for workspace discovery, only when digests are expected.

    Without digests discovery keeps its ambient runner, so behaviour is as
    before. With them it uses the injected runner, or one that hides the
    caller's registry tokens, so ``cargo metadata`` output cannot leak one.
    ``scope`` is the run's open secret scope, which that runner extends with
    the tokens each command brings.

    Returns
    -------
    CommandRunner | None
        The runner to install around discovery, or ``None`` for the ambient one.
    """
    environment = options.cargo_environment
    if scope is None or environment is None:
        return None
    return options.command_runner or redacting_runner(
        scope, cargo_home=environment.credential_homes or environment.cargo_home
    )


def registry_defaults_at(
    starts: cabc.Iterable[tuple[str, pathlib.Path]],
    environment: publish_digest_config.CargoEnvironment,
    *,
    read: cabc.Callable[
        [pathlib.Path, pathlib.Path | None], cabc.Iterable[str | None]
    ] = configured_registry_defaults,
) -> cabc.Iterator[publish_digest_config.RegistryDefault]:
    """Resolve registry inputs for the policy through the supplied adapter.

    Yields
    ------
    RegistryDefault
        The effective registry and its location label for each Cargo invocation.
    """
    for label, start in starts:
        configured = (
            () if environment.default_registry else read(start, environment.cargo_home)
        )
        default = publish_digest_config.effective_default_registry(
            environment.default_registry, configured
        )
        yield publish_digest_config.RegistryDefault(label, default)


def refuse_staged_defaults(
    plan: PublishPlan, staging_root: pathlib.Path, options: PublishOptions
) -> None:
    """Refuse an alternate default registry that only the staged paths see.

    Cargo runs from the staged crate roots, whose ancestors (the staging
    directory's parents) differ from the checkout's, so configuration there is
    invisible to the check made before staging. This runs after staging and
    before anything is packaged.
    """
    if options.expect_digests is None or options.cargo_environment is None:
        return
    starts = [("the staged workspace", staging_root)]
    starts += [
        (
            f"staged crate {crate.name}",
            resolve_staged_crate_root(crate, plan, staging_root),
        )
        for crate in plan.publishable
    ]
    publish_digest_config.refuse_alternate_default_at(
        registry_defaults_at(starts, options.cargo_environment)
    )


def command_runner(options: PublishOptions, scope: SecretScope | None) -> CommandRunner:
    """Return the injected runner, or the default one.

    With digests expected (``scope`` is the run's open secret scope) the
    default runner hides the caller's registry tokens from subprocess output,
    so a programmatic caller gets the same protection as the command line.

    Returns
    -------
    CommandRunner
        The runner for this publish.
    """
    if options.command_runner is not None:
        return options.command_runner
    environment = options.cargo_environment
    if scope is None or environment is None:
        return publish_execution.invoke
    return redacting_invoke(
        scope, cargo_home=environment.credential_homes or environment.cargo_home
    )


@dc.dataclass(frozen=True, slots=True)
class DigestCheckContext:
    """Workspace and command dependencies for digest verification."""

    workspace_root: pathlib.Path
    runner: CommandRunner
    redact: cabc.Callable[[str], str]


def digest_checks(
    options: PublishOptions,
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
    expected = load_expected_digests(
        options, context.workspace_root, redact=context.redact
    )
    if expected is None or options.cargo_environment is None:
        return None
    plan = plan_for()
    recheck_plan(plan, expected, options)
    fetch = options.published_digest_fetcher
    if fetch is None:
        fetch = functools.partial(fetch_crates_io_digest, observe=FetchTelemetry)
    return create_verifier(expected, context.runner, fetch, redact=context.redact)


def recheck_plan(
    plan: PublishPlan,
    expected: publish_digests.ExpectedDigests,
    options: PublishOptions,
) -> None:
    """Require the planned crates to match the recorded identities and registry."""
    if options.cargo_environment is not None:
        starts = [("the workspace", plan.workspace_root)]
        starts += [
            (f"crate {crate.name}", crate.root_path) for crate in plan.publishable
        ]
        publish_digest_config.refuse_alternate_default_at(
            registry_defaults_at(starts, options.cargo_environment)
        )
    publish_digests.validate_against_plan(expected, plan)
    publish_digests.require_crates_io_crates(plan)


def load_expected_digests(
    options: PublishOptions,
    workspace_root: pathlib.Path,
    *,
    redact: cabc.Callable[[str], str] = str,
) -> publish_digests.ExpectedDigests | None:
    """Read the ``--expect-digests`` file, if one was given, before any work."""
    if options.expect_digests is None:
        return None
    return publish_digest_files.load_expected_digests(
        workspace_root / options.expect_digests, redact=redact
    )


def hidden_secrets(
    options: PublishOptions,
) -> contextlib.AbstractContextManager[SecretScope | None]:
    """Hide the caller's registry tokens from shown messages for a digest run.

    Returns
    -------
    contextlib.AbstractContextManager[SecretScope | None]
        :func:`~lading.utils.secret_scope.use_secrets` for the known secrets,
        yielding the scope the run's runners extend, or a no-op yielding
        ``None`` when digests are not expected.
    """
    environment = options.cargo_environment
    if options.expect_digests is None or environment is None:
        return contextlib.nullcontext()
    return use_secrets(environment.secrets)


def archive_summary(verifier: ArchiveVerifier) -> tuple[str, ...]:
    """Render the verifier's outcomes for the publish summary.

    Returns
    -------
    tuple[str, ...]
        A header naming the digest file, then one line per decided crate.
    """
    header = f"Archive checks against {verifier.expected.source}:"
    lines = (
        f"- {decided.crate} {decided.version}: {decided.outcome.value} "
        f"({decided.detail})"
        for decided in verifier.outcomes
    )
    return (header, *lines)


def render_summary(
    plan_message: str,
    staged: StagedWorkspace,
    verifier: ArchiveVerifier | None,
) -> str:
    """Join the plan, staging fate, and archive checks into the run summary.

    Called after the staging block ends, not inside it: the removal happens as
    the block exits and can fail, so asking about it from within would report
    a tree as gone whenever `shutil.rmtree` raised.

    Returns
    -------
    str
        The plan, then the staging summary, then any archive-check lines.
    """
    lines = format_preparation_summary(staged.preparation, retained=staged.retained)
    if verifier is not None:
        lines = (*lines, "", *archive_summary(verifier))
    return f"{plan_message}\n\n" + "\n".join(lines)
