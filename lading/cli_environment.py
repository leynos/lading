"""Resolve Cargo registry inputs from the environment supplied by the CLI."""

import collections.abc as cabc
import os
from pathlib import Path

from lading.commands.publish_digest_config import CargoEnvironment
from lading.runtime.credentials import (
    read_credential_files,
    warn_about_credential_files,
)
from lading.runtime.redacting_runner import (
    CargoCredentialHomes,
    has_ambiguous_home,
    invocation_cargo_home,
    unix_account_cargo_home,
)
from lading.utils.redaction import ordered_secrets, registry_token_values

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
    found = read_credential_files(homes.for_command(None, None))
    secrets = ordered_secrets((*known, *found.tokens))
    warn_about_credential_files(found.failures, secrets=secrets)
    return CargoEnvironment(
        default_registry=environment.get(CARGO_REGISTRY_DEFAULT_ENV_VAR),
        cargo_home=homes.inherited,
        secrets=secrets,
        credential_homes=homes,
    )
