"""Translate publish CLI flags into command options.

The Cyclopts adapter calls publish_options to resolve mode-dependent
flags, record the pre-flight override's provenance and pass the checked
environment and runner to the publication coordinator.
"""

import typing as typ

from lading.cli_helpers import (
    _resolve_allow_unpublished_workspace_deps,
    _skip_preflight_override,
)
from lading.commands.publish_options import PublishOptions

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.cli_options import PublishFlags
    from lading.cli_redaction import CheckedPublishContext
    from lading.runtime import CommandRunner


def _resolve_allow_dirty(flags: PublishFlags) -> bool:
    """Resolve ``--forbid-dirty`` against the publish mode.

    An explicit flag wins in both directions. When omitted, live publication
    forbids a dirty working tree and a dry run allows one, where rehearsing
    uncommitted work is useful.

    Returns
    -------
    bool
        ``True`` when a dirty working tree is allowed, ``False`` when it is
        forbidden.
    """
    if flags.forbid_dirty is not None:
        return not flags.forbid_dirty
    return not flags.live


def publish_options(
    flags: PublishFlags,
    command_runner: CommandRunner,
    checked: CheckedPublishContext | None,
    environ: cabc.Mapping[str, str],
) -> PublishOptions:
    """Translate the CLI flag bundle into the publish command's options."""
    return PublishOptions(
        allow_dirty=_resolve_allow_dirty(flags),
        live=flags.live,
        allow_unpublished_workspace_deps=_resolve_allow_unpublished_workspace_deps(
            live=flags.live,
            allow_unpublished_workspace_deps=flags.allow_unpublished_workspace_deps,
        ),
        # Labelled, not resolved: only the CLI can tell the flag from its
        # environment variable, while resolving an absent value against
        # `[preflight] skip` stays with the publish command.
        skip_preflight=_skip_preflight_override(
            skip_preflight=flags.skip_preflight, environment=environ
        ),
        # Forwarded unresolved for the same reason: only the publish command
        # knows whether a dry run makes the check inapplicable.
        require_tag=flags.require_tag,
        # Forwarded unresolved: a report path implying the measurement is the
        # publish command's decision, so library callers behave the same.
        sccache_stats=flags.sccache_stats,
        sccache_stats_json=flags.sccache_stats_json,
        summary_json=flags.summary_json,
        # --keep-staging is the negative of the option it sets: retaining the
        # staged copy is the exception, so the flag names the exception.
        cleanup=not flags.keep_staging,
        expect_digests=flags.expect_digests,
        record_digests=flags.record_digests,
        # Read here, at the composition root, so the publish command stays
        # free of ambient state. Only an expectation run consults it.
        cargo_environment=None if checked is None else checked.environment,
        scope=None if checked is None else checked.scope,
        command_runner=command_runner,
    )
