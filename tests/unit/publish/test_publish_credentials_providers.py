"""Tests for Cargo credential-provider selection in the publish check."""

from pathlib import Path

import pytest

from lading.commands.publish_credentials import (
    CredentialCheckOutcome,
    CredentialSourceKind,
    CredentialSourceState,
)

from .conftest import make_workspace
from .credential_test_helpers import (
    CheckSetup,
    crate_with_registries,
    run_check,
    single_check,
    source_states,
)


def test_registry_specific_provider_replaces_the_global_list(tmp_path: Path) -> None:
    """A per-registry provider is the only provider Cargo considers."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registry]\n"
                'global-credential-providers = ["cargo:token"]\n'
                'credential-provider = "cargo:libsecret"\n'
            )
        ),
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.PROVIDER_DEFERRED,
        CredentialSourceKind.PROVIDER,
    ), "a registry-specific provider must defer the check"
    assert "credential provider cargo:libsecret" in source_states(check), (
        "the deferred provider must be named by its identifier"
    )


def test_array_form_registry_provider_is_deferred(tmp_path: Path) -> None:
    """Cargo's array spelling of credential-provider is retained."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registry]\n"
                'credential-provider = ["cargo:libsecret", "--account", "example"]\n'
            )
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "an array-form provider must defer the check"
    )
    identifiers = source_states(check)
    assert "credential provider cargo:libsecret" in identifiers, (
        "the array-form provider must be named by its path"
    )
    assert all("--account" not in identifier for identifier in identifiers), (
        "provider arguments must never be retained"
    )


def test_global_providers_are_considered_from_the_end(tmp_path: Path) -> None:
    """The last global provider has the highest precedence."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registry]\n"
                'global-credential-providers = ["cargo:token", "cargo:libsecret"]\n'
            )
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "the last global provider must be tried first"
    )
    assert set(source_states(check)) == {"credential provider cargo:libsecret"}, (
        "the last configured provider must be tried first, without token checks"
    )


def test_provider_after_cargo_token_is_deferred(tmp_path: Path) -> None:
    """A later non-token provider may still supply credentials, so deferral wins."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registry]\n"
                'global-credential-providers = ["cargo:libsecret", "cargo:token"]\n'
            )
        ),
    )

    check = single_check(report)
    states = source_states(check)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.PROVIDER_DEFERRED,
        CredentialSourceKind.PROVIDER,
    ), "a fallback provider after cargo:token must defer the check"
    assert states["environment variable CARGO_REGISTRY_TOKEN"] is (
        CredentialSourceState.ABSENT
    ), "the token environment variable must be reported absent before the fallback"
    assert states["credential provider cargo:libsecret"] is (
        CredentialSourceState.CONFIGURED
    ), "the fallback provider must be reported configured"


def test_environment_provider_list_is_appended_to_the_file_list(
    tmp_path: Path,
) -> None:
    """Cargo keeps file providers as fallbacks after the environment entries."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=('[registry]\nglobal-credential-providers = ["cargo:libsecret"]\n'),
            environ={"CARGO_REGISTRY_GLOBAL_CREDENTIAL_PROVIDERS": "cargo:token"},
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "the file-configured provider must remain a fallback"
    )
    assert "credential provider cargo:libsecret" in source_states(check), (
        "the retained file provider must be named"
    )


@pytest.mark.parametrize(
    "alias_value",
    [
        pytest.param('"cargo:token"', id="string"),
        pytest.param('["cargo:token"]', id="array"),
    ],
)
def test_credential_alias_resolves_to_the_token_provider(
    tmp_path: Path, alias_value: str
) -> None:
    """Both alias spellings resolving to cargo:token read the credentials file."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                f"[credential-alias]\nlocal = {alias_value}\n"
                "[registry]\n"
                'global-credential-providers = ["local"]\n'
            ),
            credentials='[registry]\ntoken = "alias-token"\n',
        ),
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.CREDENTIALS_FILE,
    ), "an alias resolving to cargo:token must read the credentials file"


def test_credential_alias_with_arguments_defers(tmp_path: Path) -> None:
    """An alias naming an external provider is deferred, exposing no arguments."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[credential-alias]\n"
                'local = "cargo-credential-example --secret value"\n'
                "[registry]\n"
                'global-credential-providers = ["local"]\n'
            )
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "an alias with arguments must defer to the external provider"
    )
    identifiers = source_states(check)
    assert "credential provider cargo-credential-example" in identifiers, (
        "the external provider must be named without its arguments"
    )
    assert all("--secret" not in identifier for identifier in identifiers), (
        "provider arguments must never be retained"
    )


def test_credential_alias_environment_override_wins_over_the_file(
    tmp_path: Path,
) -> None:
    """CARGO_CREDENTIAL_ALIAS_<NAME> replaces the file's alias.

    Cargo reads ``[credential-alias]`` through its configuration system, so the
    environment override takes precedence. Following the file value instead
    would report a missing plaintext token and stop a publish Cargo could run.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[credential-alias]\n"
                'local = "cargo:token"\n'
                "[registry]\n"
                'global-credential-providers = ["local"]\n'
            ),
            environ={"CARGO_CREDENTIAL_ALIAS_LOCAL": "cargo:libsecret"},
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "the environment alias must defer to libsecret, not read plaintext"
    )
    assert "credential provider cargo:libsecret" in source_states(check), (
        "the environment-selected provider must be named"
    )


def test_credential_alias_cannot_shadow_a_built_in_provider(tmp_path: Path) -> None:
    """An alias naming a built-in provider is ignored, as Cargo does.

    Cargo warns that the alias would shadow a built-in provider and keeps the
    built-in. Treating libsecret as plaintext token storage would stop the
    publish even though Cargo can authenticate.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[credential-alias]\n"
                '"cargo:libsecret" = "cargo:token"\n'
                "[registry]\n"
                'credential-provider = "cargo:libsecret"\n'
            )
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.PROVIDER_DEFERRED, (
        "a built-in provider must not be replaced by an alias"
    )
    assert "credential provider cargo:libsecret" in source_states(check), (
        "the built-in provider must still be the deferred provider"
    )


def test_token_is_found_under_the_name_cargo_resolves_by_index_url(
    tmp_path: Path,
) -> None:
    """A token set under the index-resolved name satisfies the publication name.

    Cargo knows the target's index URL and discovers the registry name by
    matching it, so a token under ``ci`` authenticates a ``private`` target
    that shares its index. Checking only ``private`` would reject a publish
    Cargo can run.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "sparse+https://registry.example.org/index/"\n'
            ),
            environ={
                "CARGO_REGISTRIES_CI_INDEX": (
                    "sparse+https://registry.example.org/index/"
                ),
                "CARGO_REGISTRIES_CI_TOKEN": "ci-token",
            },
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    check = single_check(report)

    assert (check.outcome, check.source) == (
        CredentialCheckOutcome.FOUND,
        CredentialSourceKind.ENVIRONMENT,
    ), "the index-resolved registry name must supply the token"


def test_ambiguous_index_url_is_not_guessed(tmp_path: Path) -> None:
    """Two names sharing an index leave the publication name in use.

    Cargo rejects an ambiguous index, so selecting one name could report a
    token Cargo will not read. The check must not invent a source.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "sparse+https://registry.example.org/index/"\n'
                "[registries.mirror]\n"
                'index = "sparse+https://registry.example.org/index/"\n'
            ),
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    check = single_check(report)

    assert check.outcome is CredentialCheckOutcome.MISSING, (
        "an ambiguous index must not be resolved to one name"
    )


def test_lowercase_index_variable_is_matched_without_a_lookup(tmp_path: Path) -> None:
    """A lower-case index variable is matched by its own value.

    Reconstructing the variable name from the discovered name would raise or
    miss the entry, stopping a check whose target token is valid.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "sparse+https://registry.example.org/index/"\n'
            ),
            environ={
                "CARGO_REGISTRIES_ci_INDEX": (
                    "sparse+https://registry.example.org/index/"
                ),
                "CARGO_REGISTRIES_CI_TOKEN": "ci-token",
            },
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    assert single_check(report).outcome is CredentialCheckOutcome.FOUND, (
        "a lower-case index variable must still resolve the registry name"
    )


def test_credential_provider_index_name_is_not_excluded(tmp_path: Path) -> None:
    """The ``CREDENTIAL_PROVIDER`` name is a registry name for Cargo.

    Cargo strips only the prefix and suffix when it discovers names, so a
    matching entry must be usable. Excluding it would leave the target
    unresolved and report a missing token Cargo can read.
    """
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "sparse+https://registry.example.org/index/"\n'
            ),
            environ={
                "CARGO_REGISTRIES_CREDENTIAL_PROVIDER_INDEX": (
                    "sparse+https://registry.example.org/index/"
                ),
                "CARGO_REGISTRIES_CREDENTIAL_PROVIDER_TOKEN": "resolved-token",
            },
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    assert single_check(report).outcome is CredentialCheckOutcome.FOUND, (
        "the CREDENTIAL_PROVIDER name must take part in discovery"
    )


def test_github_index_path_matching_folds_case(tmp_path: Path) -> None:
    """Cargo folds a GitHub index path, so the names match regardless of case."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "https://github.com/Rust-Lang/Crates.io-Index"\n'
            ),
            environ={
                "CARGO_REGISTRIES_CI_INDEX": (
                    "https://github.com/rust-lang/crates.io-index"
                ),
                "CARGO_REGISTRIES_CI_TOKEN": "ci-token",
            },
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    assert single_check(report).outcome is CredentialCheckOutcome.FOUND, (
        "a GitHub index path must match case-insensitively"
    )


def test_non_github_index_path_matching_keeps_case(tmp_path: Path) -> None:
    """A non-GitHub path is case-sensitive, so a differing path must not match."""
    report, _root, _home = run_check(
        tmp_path,
        CheckSetup(
            config=(
                "[registries.private]\n"
                'index = "sparse+https://registry.example.org/Index/"\n'
            ),
            environ={
                "CARGO_REGISTRIES_CI_INDEX": (
                    "sparse+https://registry.example.org/index/"
                ),
                "CARGO_REGISTRIES_CI_TOKEN": "ci-token",
            },
            workspace=make_workspace(
                tmp_path / "workspace",
                crate_with_registries(
                    tmp_path / "workspace", "alpha", registries=("private",)
                ),
            ),
        ),
    )

    assert single_check(report).outcome is CredentialCheckOutcome.MISSING, (
        "a non-GitHub path must not match across case"
    )
