"""Predict Cargo's registry credentials before a live publish starts.

``lading publish --live`` runs the pre-flight, stages the workspace, and
packages each crate before the first ``cargo publish``. If the credentials are
missing, all of that work is wasted and Cargo's failure names no credential
source. This module resolves the credential source Cargo would use, fails when
it is provably absent, and reports where Cargo looked.

The resolver is a read-only query: it reads the environment and the
discovered Cargo configuration and credentials files, retains only token
presence, and returns frozen value objects. It performs no writes, logs
nothing, and raises nothing for a missing token. Reporting, metrics, and the
failure are applied by :func:`ensure_publish_credentials`, which the publish
command calls only for live runs. Dry runs never invoke either function.

Each publishable crate is resolved against the Cargo configuration Cargo would
read from its own staged directory, because a member-level ``.cargo`` file can
differ from the workspace root's. Results are then merged per registry, with a
definitive absence outranking every other outcome.

Reading lives in :mod:`lading.commands.publish_cargo_files`, merging and
provider precedence in :mod:`lading.commands.publish_cargo_config`, the
per-registry decision in :mod:`lading.commands.publish_credential_checks`, the
shared result types in :mod:`lading.commands.publish_credential_model`, and
reporting in :mod:`lading.commands.publish_credential_report`.

Examples
--------
```python
from pathlib import Path

from lading.config import LadingConfig
from lading.commands.publish_credentials import (
    CredentialCheckOptions,
    check_publish_credentials,
)

report = check_publish_credentials(
    workspace_root=Path("."),
    configuration=LadingConfig(),
    options=CredentialCheckOptions(environ={"CARGO_REGISTRY_TOKEN": "example"}),
)
assert report.checks[0].outcome.value == "found"
```
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import os
import typing as typ
from pathlib import Path

from lading.commands.publish_cargo_files import discover_credential_file
from lading.commands.publish_cargo_home import resolve_cargo_home
from lading.commands.publish_credential_checks import check_registry
from lading.commands.publish_credential_model import (
    CredentialCheckOutcome,
    CredentialCheckReport,
    CredentialSourceCheck,
    CredentialSourceKind,
    CredentialSourceState,
    RegistryCredentialCheck,
    RegistrySources,
)
from lading.commands.publish_credential_report import (
    PUBLISH_CREDENTIALS_CHECK_METRIC as PUBLISH_CREDENTIALS_CHECK_METRIC,
)
from lading.commands.publish_credential_report import (
    emit_report,
    format_credentials_error,
)
from lading.commands.publish_credential_targets import (
    CredentialTarget,
    ResolveContext,
    default_registry,
    publish_targets,
)
from lading.commands.publish_errors import PublishCredentialsError

if typ.TYPE_CHECKING:
    from lading.config import LadingConfig
    from lading.workspace import WorkspaceGraph

LOGGER = logging.getLogger(__name__)

_SOURCE_STATE_PRECEDENCE: dict[CredentialSourceState, int] = {
    CredentialSourceState.SHADOWED: 0,
    CredentialSourceState.ABSENT: 1,
    CredentialSourceState.MALFORMED: 2,
    CredentialSourceState.UNREADABLE: 3,
    CredentialSourceState.UNVERIFIED: 4,
    CredentialSourceState.CONFIGURED: 5,
    CredentialSourceState.FOUND: 6,
}

_OUTCOME_PRECEDENCE: dict[CredentialCheckOutcome, int] = {
    CredentialCheckOutcome.NOT_APPLICABLE: 0,
    CredentialCheckOutcome.PROVIDER_DEFERRED: 1,
    CredentialCheckOutcome.FOUND: 2,
    CredentialCheckOutcome.INDETERMINATE: 3,
    CredentialCheckOutcome.MISSING: 4,
}


@dc.dataclass(frozen=True, slots=True)
class CredentialCheckOptions:
    """Optional environment and staging context for the credential check.

    Attributes
    ----------
    environ : cabc.Mapping[str, str] | None
        Environment Cargo commands will inherit. :data:`None` uses
        :data:`os.environ`.
    staging_parent : Path | None
        Directory the staged workspace is created under. Its configuration has
        lower precedence than the staged workspace's own files.
    """

    environ: cabc.Mapping[str, str] | None = None
    staging_parent: Path | None = None


def check_publish_credentials(
    *,
    workspace_root: Path,
    configuration: LadingConfig,
    workspace: WorkspaceGraph | None = None,
    options: CredentialCheckOptions | None = None,
) -> CredentialCheckReport:
    """Resolve the credentials a live publish would need.

    Parameters
    ----------
    workspace_root : Path
        Normalized workspace root. A relative ``CARGO_HOME`` uses it as the
        base when no crate is being checked.
    configuration : LadingConfig
        Active lading configuration, supplying ``publish.exclude``.
    workspace : WorkspaceGraph | None, optional
        Workspace graph whose publishable crates determine the target
        registries and whose crate directories contribute configuration
        layers. When :data:`None`, only the default registry is checked and
        :attr:`CredentialCheckReport.registry_restrictions_inspected` is
        :data:`False`.
    options : CredentialCheckOptions | None, optional
        Environment and staging context. :data:`None` uses :data:`os.environ`
        with no staging parent.

    Returns
    -------
    CredentialCheckReport
        One merged check per target registry, or one ``not-applicable`` check
        when the graph has no publishable crates.
    """
    active_options = CredentialCheckOptions() if options is None else options
    active_environ = (
        os.environ if active_options.environ is None else active_options.environ
    )
    context = ResolveContext(
        workspace_root=workspace_root,
        configuration=configuration,
        environ=active_environ,
        staging_parent=active_options.staging_parent,
    )
    targets = publish_targets(workspace, context)
    if not targets:
        return _not_applicable_report(context, workspace)
    checks = tuple(_check_target(target, context) for target in targets)
    return CredentialCheckReport(
        checks=_merge_registry_checks(checks),
        registry_restrictions_inspected=workspace is not None,
    )


def ensure_publish_credentials(
    *,
    workspace_root: Path,
    configuration: LadingConfig,
    workspace: WorkspaceGraph | None = None,
    options: CredentialCheckOptions | None = None,
) -> CredentialCheckReport:
    """Check credentials, log and count the outcome, and fail when absent.

    Parameters
    ----------
    workspace_root : Path
        Normalized workspace root.
    configuration : LadingConfig
        Active lading configuration.
    workspace : WorkspaceGraph | None, optional
        Workspace graph whose publishable crates determine the target
        registries.
    options : CredentialCheckOptions | None, optional
        Environment and staging context. :data:`None` uses :data:`os.environ`
        with no staging parent.

    Returns
    -------
    CredentialCheckReport
        The completed report, returned when no target registry is missing.

    Raises
    ------
    PublishCredentialsError
        When any target registry has no resolvable credentials. The message
        names the registries, every checked source, and the effective
        ``CARGO_HOME``.
    """
    report = check_publish_credentials(
        workspace_root=workspace_root,
        configuration=configuration,
        workspace=workspace,
        options=options,
    )
    emit_report(report)
    missing = tuple(
        check
        for check in report.checks
        if check.outcome is CredentialCheckOutcome.MISSING
    )
    if missing:
        message = format_credentials_error(missing)
        LOGGER.error(message)
        raise PublishCredentialsError(message)
    return report


def _check_target(
    target: CredentialTarget, context: ResolveContext
) -> RegistryCredentialCheck:
    """Check one crate's target registry from that crate's Cargo views."""
    return check_registry(
        RegistrySources(
            registry=target.registry,
            configuration=target.configuration,
            credentials=discover_credential_file(target.cargo_home),
            cargo_home=target.cargo_home,
            cargo_home_is_relative=target.cargo_home_is_relative,
            environ=context.environ,
            crate=target.crate,
        )
    )


def _merge_registry_checks(
    checks: cabc.Sequence[RegistryCredentialCheck],
) -> tuple[RegistryCredentialCheck, ...]:
    """Merge per-crate checks by registry, keeping the worst outcome.

    A registry is reported once. Its outcome is the highest-precedence result
    among the crates that target it, so a definitive absence is never hidden
    by another crate's success.

    Returns
    -------
    tuple[RegistryCredentialCheck, ...]
        One merged check per registry, in first-seen order.
    """
    grouped: dict[str, list[RegistryCredentialCheck]] = {}
    for check in checks:
        grouped.setdefault(check.registry, []).append(check)
    return tuple(_merge_checks(group) for group in grouped.values())


def _merge_checks(
    checks: cabc.Sequence[RegistryCredentialCheck],
) -> RegistryCredentialCheck:
    """Return the worst outcome and the evidence that produced it.

    A ``missing`` result keeps only the failing crate's sources, so the error
    names the configuration that needs repair rather than listing a sibling
    crate's success beside a claim that nothing was found. The crates that did
    resolve the registry are recorded separately so the operator can see that
    only one crate needs repair. Any other outcome reports every contributing
    source once.

    Returns
    -------
    RegistryCredentialCheck
        The chosen outcome with the sources that support it recorded once, and
        the sibling crates that succeeded when the chosen outcome is missing.
    """
    chosen = max(checks, key=lambda check: _OUTCOME_PRECEDENCE[check.outcome])
    if chosen.outcome is CredentialCheckOutcome.MISSING:
        return dc.replace(chosen, sibling_successes=_sibling_successes(checks))
    sources: dict[str, CredentialSourceCheck] = {}
    for check in checks:
        for source in check.checked_sources:
            existing = sources.get(source.identifier)
            if (
                existing is None
                or _SOURCE_STATE_PRECEDENCE[source.state]
                > _SOURCE_STATE_PRECEDENCE[existing.state]
            ):
                sources[source.identifier] = source
    return dc.replace(chosen, checked_sources=tuple(sources.values()))


def _sibling_successes(
    checks: cabc.Sequence[RegistryCredentialCheck],
) -> tuple[tuple[str, CredentialSourceKind], ...]:
    """Return the crates that resolved the registry, with their winning source."""
    return tuple(
        (check.crate, check.source)
        for check in checks
        if check.outcome is CredentialCheckOutcome.FOUND and check.crate is not None
    )


def _not_applicable_report(
    context: ResolveContext, workspace: WorkspaceGraph | None
) -> CredentialCheckReport:
    """Return the report for a workspace with no publishable crate."""
    base = context.workspace_root
    cargo_home, is_relative = resolve_cargo_home(context.environ, base=base)
    credentials = discover_credential_file(cargo_home)
    registry = default_registry(context, crate_root=None)
    return CredentialCheckReport(
        checks=(
            RegistryCredentialCheck(
                registry=registry,
                outcome=CredentialCheckOutcome.NOT_APPLICABLE,
                source=CredentialSourceKind.NONE,
                cargo_home=cargo_home,
                cargo_home_is_relative=is_relative,
                credentials_path=credentials.path,
                checked_sources=(),
            ),
        ),
        registry_restrictions_inspected=workspace is not None,
    )


__all__ = [
    "PUBLISH_CREDENTIALS_CHECK_METRIC",
    "CredentialCheckOptions",
    "CredentialCheckOutcome",
    "CredentialCheckReport",
    "CredentialSourceCheck",
    "CredentialSourceKind",
    "CredentialSourceState",
    "RegistryCredentialCheck",
    "check_publish_credentials",
    "ensure_publish_credentials",
    "resolve_cargo_home",
]
