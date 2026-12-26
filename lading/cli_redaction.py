"""Protect checked publish diagnostics from CLI startup through dispatch.

Open the secret scope before argument parsing or credential discovery,
extend it with the discovered values and provide the protected context
to the CLI command adapter. Format CLI errors through the same scope.
"""

import collections.abc as cabc
import dataclasses as dc
import sys
import typing as typ
from contextlib import AbstractContextManager, contextmanager, nullcontext

from lading.cli_environment import read_cargo_environment
from lading.runtime.credentials import warn_about_credential_files
from lading.utils.log_redaction import protect_process_logging
from lading.utils.redaction import registry_token_values
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    from lading.commands.publish_digest_config import CargoEnvironment
    from lading.utils.secret_scope import SecretScope


@dc.dataclass(frozen=True, slots=True)
class CheckedPublishContext:
    """The resolved environment and the open scope for a checked invocation."""

    environment: CargoEnvironment
    scope: SecretScope


def hidden_for(
    tokens: cabc.Sequence[str], environ: cabc.Mapping[str, str]
) -> AbstractContextManager[SecretScope | None]:
    """Keep parser, configuration and command diagnostics in a checked scope.

    The option can be present even when parsing fails, so open the scope
    before dispatch. ``environ`` is the mapping supplied by the entry point.

    Returns
    -------
    AbstractContextManager[SecretScope | None]
        The protected scope for checked publication, or a no-op.
    """
    digest_options = {"--expect-digests", "--record-digests"}
    if not any(token.partition("=")[0] in digest_options for token in tokens):
        return nullcontext()
    return _hide_cli_diagnostics(environ)


@contextmanager
def _hide_cli_diagnostics(
    environ: cabc.Mapping[str, str],
) -> cabc.Generator[SecretScope]:
    """Protect startup before configuration loads and the app dispatches."""
    with protected_environment(environ) as checked:
        yield checked.scope


@contextmanager
def protected_environment(
    environ: cabc.Mapping[str, str], *, parent: SecretScope | None = None
) -> cabc.Generator[CheckedPublishContext]:
    """Protect checked publication before reading Cargo's credentials.

    A direct call opens its own scope. A CLI publication binds its parent
    parser scope so that newly learned values remain hidden at final display.

    Yields
    ------
    CheckedPublishContext
        The environment and scope shared by workspace discovery and publication.
    """
    with (
        use_secrets(registry_token_values(environ), parent=parent) as scope,
        protect_process_logging(scope),
    ):
        environment, failures = read_cargo_environment(environ)
        scope.hide(environment.secrets)
        warn_about_credential_files(failures, secrets=scope.secrets)
        yield CheckedPublishContext(environment, scope)


def print_error(message: str, *, redact: cabc.Callable[[str], str] = str) -> None:
    """Render a diagnostic using the caller's display redactor."""
    print(redact(message), file=sys.stderr)
