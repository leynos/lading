"""Read Cargo settings and credentials for the checked publish CLI.

Build the CargoEnvironment from the supplied environment and candidate
Cargo homes. Return file failures so cli_redaction can report them after
installing the collected credentials in its secret scope.
"""

import collections.abc as cabc
import os
import typing as typ
from pathlib import Path

from lading.commands.publish_digest_config import CargoEnvironment
from lading.runtime.credentials import read_credential_files
from lading.runtime.redacting_runner import (
    CargoCredentialHomes,
    has_ambiguous_home,
    invocation_cargo_home,
    unix_account_cargo_home,
)
from lading.utils.redaction import ordered_secrets, registry_token_values

if typ.TYPE_CHECKING:
    from lading.runtime.credentials import CredentialFileFailure

CARGO_REGISTRY_DEFAULT_ENV_VAR = "CARGO_REGISTRY_DEFAULT"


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


def read_cargo_environment(
    environment: cabc.Mapping[str, str],
) -> tuple[CargoEnvironment, tuple[CredentialFileFailure, ...]]:
    """Resolve the Cargo environment a digest-checked publish depends on.

    Read here, at the composition root, so no other module touches the ambient
    environment: the default registry, Cargo's home, and every registry token
    value from the environment or the credentials file.

    Returns
    -------
    tuple[CargoEnvironment, tuple[CredentialFileFailure, ...]]
        The resolved environment and credential-file failures for the caller.
    """
    homes = _resolve_credential_homes(environment)
    known = registry_token_values(environment)
    found = read_credential_files(homes.for_command(None, None))
    secrets = ordered_secrets((*known, *found.tokens))
    resolved = CargoEnvironment(
        default_registry=environment.get(CARGO_REGISTRY_DEFAULT_ENV_VAR),
        cargo_home=homes.inherited,
        secrets=secrets,
        credential_homes=homes,
    )
    return resolved, found.failures
