"""Resolve Cargo registry inputs from the environment supplied by the CLI."""

import collections.abc as cabc
import os
from pathlib import Path

from lading.commands.publish_digest_config import CargoEnvironment
from lading.runtime.credentials import credential_file_tokens
from lading.runtime.redacting_runner import (
    CargoCredentialHomes,
    has_ambiguous_home,
    invocation_cargo_home,
    unix_account_cargo_home,
)
from lading.utils.redaction import registry_token_values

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
