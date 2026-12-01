"""Resolve the process environment for the command-line entry point.

The entry point is the composition root: it is the one place that reads the
ambient environment and hands the result inward. For ``lading publish
--expect-digests`` that result is a
:class:`~lading.commands.publish_digest_config.CargoEnvironment` (default
registry, Cargo home, registry token values) and, for the duration of the
command, a scope that hides those token values from everything lading prints.
"""

import collections.abc as cabc
import os
import sys
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path

from lading.commands.publish_digest_config import CargoEnvironment
from lading.runtime.credentials import credential_file_tokens
from lading.runtime.redacting_runner import (
    CargoCredentialHomes,
    has_ambiguous_home,
    invocation_cargo_home,
    unix_account_cargo_home,
)
from lading.utils.log_redaction import protect_scope_logging
from lading.utils.redaction import registry_token_values
from lading.utils.secret_scope import SecretScope, use_secrets

# Cargo's own variable naming the registry `cargo publish` targets by default.
# `--expect-digests` can only compare against crates.io, so it is read to refuse
# a run that would publish elsewhere.
CARGO_REGISTRY_DEFAULT_ENV_VAR = "CARGO_REGISTRY_DEFAULT"


def hidden_for(
    tokens: cabc.Sequence[str], environ: cabc.Mapping[str, str]
) -> AbstractContextManager[SecretScope | None]:
    """Hide registry credentials from everything this invocation shows.

    Only a digest-checked publish (``--expect-digests``) activates them, so any
    other invocation behaves as it did before the option existed. The scope
    wraps the whole of ``main``, error printing included.

    Parameters
    ----------
    tokens : cabc.Sequence[str]
        The command-line arguments.
    environ : cabc.Mapping[str, str]
        The environment the invocation runs with; only ``main``, the
        composition root, passes ``os.environ``.

    Returns
    -------
    AbstractContextManager[SecretScope | None]
        The protected scope for checked publication, or a no-op.

    Examples
    --------
    >>> with hidden_for(["bump", "1.2.3"], {"CARGO_REGISTRY_TOKEN": "abc"}) as scope:
    ...     scope is None
    True
    """
    if not any(token.partition("=")[0] == "--expect-digests" for token in tokens):
        return nullcontext()
    return _hidden_digest_run(environ)


@contextmanager
def _hidden_digest_run(
    environ: cabc.Mapping[str, str],
) -> cabc.Generator[SecretScope]:
    """Hide the environment's token values first, then the credentials file's.

    Resolving the Cargo environment reads the credentials file and can warn
    about it, quoting a path that may itself hold a token. The values the
    environment already names are therefore active before that read, and the
    file's own are added once it has been read.

    Yields
    ------
    SecretScope
        The live redactor for the current invocation.
    """
    # Logs emitted while resolving credentials or dispatching may originate
    # outside this module. Keep the process-wide hooks for the invocation.
    with (
        use_secrets(registry_token_values(environ)) as scope,
        protect_scope_logging(scope),
    ):
        scope.hide(cargo_environment(environ).secrets)
        yield scope


def hidden_environment(environ: cabc.Mapping[str, str]) -> CargoEnvironment:
    """Resolve the Cargo environment with the environment's tokens already hidden.

    Reading the credentials file can warn about it, quoting a path that may hold
    a token, so the values the environment names are activated first. This is
    for callers outside :func:`hidden_for`'s scope, such as ``publish`` called
    directly.

    Returns
    -------
    CargoEnvironment
        The resolved environment.
    """
    with (
        use_secrets(registry_token_values(environ)) as scope,
        protect_scope_logging(scope),
    ):
        return cargo_environment(environ)


def print_error(message: str, *, redact: cabc.Callable[[str], str] = str) -> None:
    """Render a diagnostic using the caller's display redactor."""
    print(redact(message), file=sys.stderr)


def _resolve_credential_homes(
    environment: cabc.Mapping[str, str],
) -> CargoCredentialHomes:
    """Resolve inherited credential locations once at the entry point."""
    account = unix_account_cargo_home()
    inherited = invocation_cargo_home(account, None, environment)
    return CargoCredentialHomes(
        inherited or Path.home() / ".cargo",
        account=account,
        inherited_legacy=has_ambiguous_home(environment, is_windows=os.name == "nt"),
    )


def cargo_environment(environment: cabc.Mapping[str, str]) -> CargoEnvironment:
    """Resolve the Cargo environment a digest-checked publish depends on.

    Read here, at the composition root, so no other module touches the ambient
    environment: the default registry, Cargo's home, and every registry token
    value from the environment or the credentials file.

    Returns
    -------
    CargoEnvironment
        The resolved environment.
    """
    homes = _resolve_credential_homes(environment)
    known = registry_token_values(environment)
    found = credential_file_tokens(homes.for_command(None, None), secrets=known)
    secrets = {*known, *found}
    return CargoEnvironment(
        default_registry=environment.get(CARGO_REGISTRY_DEFAULT_ENV_VAR),
        cargo_home=homes.inherited,
        secrets=tuple(sorted(secrets, key=lambda value: (-len(value), value))),
        credential_homes=homes,
    )
