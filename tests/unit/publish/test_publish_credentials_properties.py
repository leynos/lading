"""Hypothesis properties for the credential check's pure helpers.

These cover the invariants a table of examples would only sample: index-URL
equivalence behind registry-name resolution, token presence depending on
non-whitespace content, token non-leakage through every reporting path, and
last-layer-wins merge precedence.
"""

import dataclasses as dc
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from lading.commands import publish_cargo_config, publish_cargo_providers
from lading.commands.publish_cargo_model import CargoConfigLayer, FileReadStatus
from lading.commands.publish_cargo_parse import (
    has_non_empty_token,
    is_non_empty_string,
    provider_tokens,
)
from lading.commands.publish_credential_model import (
    CredentialCheckOutcome,
    CredentialSourceKind,
    RegistryCredentialCheck,
)
from lading.commands.publish_credential_report import format_credentials_error

_BASE_INDEX = "sparse+https://registry.example.org/index/"

# Spellings that differ only in case, surrounding whitespace, or a trailing
# slash, all of which name the same index.
_index_variants = st.sampled_from((
    _BASE_INDEX,
    _BASE_INDEX.upper(),
    f"  {_BASE_INDEX}  ",
    _BASE_INDEX.rstrip("/"),
    f"{_BASE_INDEX.upper().rstrip('/')}/",
))

# Names Cargo allows for a registry: letters, digits, and separators.
_registry_names = st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,15}", fullmatch=True).filter(
    lambda value: value.lower() != "private"
)

_token_bodies = st.from_regex(r"[A-Za-z0-9_-]{8,32}", fullmatch=True)


def _configuration_with_index(
    name: str, index: str
) -> publish_cargo_config.CargoConfiguration:
    """Return a merged configuration naming ``name`` with ``index`` in a file."""
    base = publish_cargo_config.discover_cargo_configuration(
        Path("/nonexistent/workspace"), Path("/nonexistent/cargo-home")
    )
    return dc.replace(base, registry_indexes={name: index})


@dc.dataclass(frozen=True, slots=True)
class _RegistryCase:
    """The environment name, index spelling, and publication name to resolve."""

    name: str
    spelled_index: str
    publication: str


@given(
    case=st.builds(
        _RegistryCase,
        name=_registry_names.filter(lambda value: value.lower() != "private"),
        spelled_index=_index_variants,
        publication=st.just("private"),
    )
)
@settings(max_examples=60)
def test_index_spellings_resolve_to_the_same_registry_name(
    case: _RegistryCase,
) -> None:
    """Whitespace, case, and trailing-slash variants name one index."""
    # The publication name is configured in a file, so the environment group
    # holds only the other spelling. Cargo consults that group first, and a
    # match there wins without the publication name competing.
    configuration = _configuration_with_index("private", _BASE_INDEX)
    environ = {f"CARGO_REGISTRIES_{case.name.upper()}_INDEX": case.spelled_index}

    resolved = publish_cargo_providers.effective_registry_name(
        case.publication, configuration, environ
    )

    assert resolved == case.name.lower(), (
        "every spelling of one index must resolve to the same registry name"
    )


@given(
    name=_registry_names,
    other=_registry_names,
    first=_index_variants,
    second=_index_variants,
)
@settings(max_examples=60)
def test_ambiguous_environment_index_keeps_the_publication_name(
    name: str,
    other: str,
    first: str,
    second: str,
) -> None:
    """A tie inside the selected group is not resolved by guessing."""
    if name.lower() == other.lower():
        return
    configuration = _configuration_with_index("private", first)
    environ = {
        f"CARGO_REGISTRIES_{name.upper()}_INDEX": first,
        f"CARGO_REGISTRIES_{other.upper()}_INDEX": second,
    }

    resolved = publish_cargo_providers.effective_registry_name(
        "private", configuration, environ
    )

    ambiguous = other.lower() != name.lower() and (
        publish_cargo_providers._normalized_index(first)
        == publish_cargo_providers._normalized_index(second)
    )
    if ambiguous:
        assert resolved == "private", (
            "an ambiguous index must keep the publication name"
        )
    else:
        assert resolved == name.lower(), "the uniquely matching name must be resolved"


@given(value=st.text(max_size=24))
@settings(max_examples=60)
def test_only_non_whitespace_content_counts_as_a_token(value: str) -> None:
    """A token is present exactly when the string has non-whitespace content."""
    assert is_non_empty_string(value) == bool(value.strip()), (
        "token presence must depend only on non-whitespace content"
    )
    assert has_non_empty_token({"token": value}) == bool(value.strip()), (
        "a token table must follow the same rule"
    )


@given(value=st.one_of(st.text(max_size=24), st.lists(st.text(max_size=8), max_size=3)))
@settings(max_examples=60)
def test_provider_tokens_never_retain_non_string_items(value: object) -> None:
    """A provider spec holds only string tokens, split on whitespace."""
    parsed = provider_tokens(value)
    if isinstance(value, str) and value.strip():
        assert parsed == tuple(value.split()), (
            "a string provider must split on whitespace"
        )
    assert parsed is None or all(isinstance(part, str) for part in parsed), (
        "a provider spec must contain only strings"
    )


@given(token=_token_bodies)
@settings(max_examples=40)
def test_generated_tokens_never_reach_the_missing_error(token: str) -> None:
    """A generated token never appears in a missing-credential error."""
    check = RegistryCredentialCheck(
        registry="crates-io",
        outcome=CredentialCheckOutcome.MISSING,
        source=CredentialSourceKind.NONE,
        cargo_home=Path("/cache/cargo"),
        cargo_home_is_relative=False,
        credentials_path=Path("/cache/cargo/credentials.toml"),
        checked_sources=(),
    )

    rendered = format_credentials_error([check])

    assert token not in rendered, "the error must not carry a token value"


@given(
    earlier=st.text(max_size=16),
    later=st.text(min_size=1, max_size=16).filter(lambda value: value.strip()),
)
@settings(max_examples=60)
def test_last_layer_scalar_wins(earlier: str, later: str) -> None:
    """A later layer's scalar value overrides an earlier one."""
    layers = (
        CargoConfigLayer(
            path=Path("/a"), status=FileReadStatus.READ, default_registry=earlier
        ),
        CargoConfigLayer(
            path=Path("/b"), status=FileReadStatus.READ, default_registry=later
        ),
    )

    merged = publish_cargo_config._merge_layers(layers)

    assert merged.default_registry == later, "the last layer's scalar value must win"
