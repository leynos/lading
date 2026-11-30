"""Token-presence queries over Cargo configuration and credentials.

The queries answer only whether a non-empty token is recorded; the value is
discarded while parsing and never reaches a caller. Keeping them separate from
the merger lets both the configuration layer and its callers share one
definition of "present".

Examples
--------
>>> from pathlib import Path
>>> from lading.commands.publish_cargo_tokens import environment_token_present
>>> environment_token_present("crates-io", {"CARGO_REGISTRY_TOKEN": "example"})
True
"""

import collections.abc as cabc
import typing as typ

from lading.commands.publish_cargo_config import (
    CRATES_IO_REGISTRY,
    registry_token_variable,
)
from lading.commands.publish_cargo_parse import is_non_empty_string

if typ.TYPE_CHECKING:
    from lading.commands.publish_cargo_model import CargoConfigLayer, CredentialFile


def environment_token_present(registry: str, environ: cabc.Mapping[str, str]) -> bool:
    """Return whether the registry's token environment variable is non-empty.

    Parameters
    ----------
    registry : str
        Registry name being published to.
    environ : cabc.Mapping[str, str]
        Environment Cargo commands will inherit.

    Returns
    -------
    bool
        ``True`` when the variable named by :func:`registry_token_variable`
        holds a non-empty string.
    """
    return is_non_empty_string(environ.get(registry_token_variable(registry)))


def credential_file_token_present(registry: str, credentials: CredentialFile) -> bool:
    """Return whether ``credentials`` records a token for ``registry``.

    Parameters
    ----------
    registry : str
        Registry name being published to.
    credentials : CredentialFile
        Parsed credentials file.

    Returns
    -------
    bool
        Whether a non-empty token was recorded.
    """
    if registry == CRATES_IO_REGISTRY:
        return credentials.crates_io_token_present
    return registry in credentials.registry_tokens


def layer_token_present(layer: CargoConfigLayer, registry: str) -> bool:
    """Return whether one configuration layer records a token for ``registry``.

    Parameters
    ----------
    layer : CargoConfigLayer
        Parsed configuration file.
    registry : str
        Registry name being published to.

    Returns
    -------
    bool
        Whether the layer's ``registry.token`` or
        ``registries.<name>.token`` held a non-empty string.
    """
    if registry == CRATES_IO_REGISTRY:
        return layer.crates_io_token_present
    return registry in layer.registry_tokens


__all__ = [
    "credential_file_token_present",
    "environment_token_present",
    "layer_token_present",
]
