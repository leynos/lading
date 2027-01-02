"""Cyclopts argument declarations for the :mod:`lading` CLI.

Extracted from :mod:`lading.cli` (issue #108) so option declarations live
apart from dispatch logic. ``cli`` re-imports every public name, so external
access through ``lading.cli`` keeps working.
"""

import dataclasses as dc
import re
import typing as typ
from pathlib import Path

from cyclopts import Parameter

from lading.utils.secret_scope import SecretScope

WORKSPACE_ROOT_ENV_VAR = "LADING_WORKSPACE_ROOT"
WORKSPACE_ROOT_REQUIRED_MESSAGE = "--workspace-root requires a value"
WORKSPACE_PARAMETER = Parameter(
    name="workspace-root",
    env_var=WORKSPACE_ROOT_ENV_VAR,
    help="Path to the Rust workspace root.",
)

_VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)


def _validate_version_argument(_hint: object, version: str) -> None:
    """Reject a non-semantic-version ``version`` via cyclopts' validator hook."""
    # Cyclopts calls validators as ``validator(type_hint, value)`` and converts a
    # raised ValueError into a formatted ValidationError, so a bad version is
    # reported through cyclopts' own error flow rather than a bare SystemExit.
    if not _VERSION_PATTERN.fullmatch(version):
        message = (
            "Invalid version argument "
            f"{version!r}. Expected semantic version in the form "
            "<major>.<minor>.<patch> with optional pre-release/build segments."
        )
        raise ValueError(message)


VERSION_PARAMETER = Parameter(
    validator=_validate_version_argument,
    help="Target semantic version (e.g., 1.2.3) to set across workspace manifests.",
)

DRY_RUN_PARAMETER = Parameter(
    name="dry-run",
    help="Preview manifest changes without writing files.",
)

DIFF_PARAMETER = Parameter(
    name="diff",
    help=(
        "With --dry-run, print a unified diff of each documentation file that "
        "would change. Requires --dry-run."
    ),
)

REBUILD_LOCKFILES_PARAMETER = Parameter(
    name="rebuild-lockfiles",
    negative="no-rebuild-lockfiles",
    help="Regenerate Cargo.lock files after manifest updates.",
)

TRUST_WORKSPACE_CARGO_CONFIG_PARAMETER = Parameter(
    name="trust-workspace-cargo-config",
    help=(
        "Approve the workspace root's own .cargo configuration for this bump. "
        "By default every bump Cargo invocation runs with a private CARGO_HOME "
        "and refuses Cargo configuration outside the workspace root; a "
        "reviewed workspace .cargo/config.toml, and the files it includes "
        "inside the workspace, are loaded only when this flag is set."
    ),
)

TRUST_README_FORMATTER_PARAMETER = Parameter(
    name="trust-readme-formatter",
    help=(
        "Allow this bump to run the program named by "
        "bump.readme.format_command in lading.toml. A bump of a workspace "
        "that configures one, dry runs included, refuses without this flag."
    ),
)

LIVE_PARAMETER = Parameter(
    name="live",
    help="Run cargo publish without --dry-run; default behaviour is dry-run.",
)

FORBID_DIRTY_PARAMETER = Parameter(
    name="forbid-dirty",
    help=("Require a clean working tree before running publish pre-flight checks."),
)

ALLOW_UNPUBLISHED_WORKSPACE_DEPS_PARAMETER = Parameter(
    name="allow-unpublished-workspace-deps",
    help=(
        "Dry-run only: downgrade cargo package failures caused by a sibling "
        "workspace crate version not yet on crates.io to a warning when the "
        "missing crate is part of the planned publish set and appears earlier "
        "in publish order. Defaults to enabled in dry-run mode. Cannot be "
        "combined with --live."
    ),
)

SKIP_PREFLIGHT_ENV_VAR = "LADING_SKIP_PREFLIGHT"
SKIP_PREFLIGHT_PARAMETER = Parameter(
    name="skip-preflight",
    env_var=SKIP_PREFLIGHT_ENV_VAR,
    help=(
        "Skip the pre-flight auxiliary builds, cargo check and cargo test "
        "when the caller has already verified the workspace; overrides the "
        "[preflight] skip setting in either direction. The Cargo.lock "
        "freshness check always runs; the working-tree check runs with "
        "--forbid-dirty."
    ),
)

SCCACHE_STATS_ENV_VAR = "LADING_SCCACHE_STATS"
SCCACHE_STATS_PARAMETER = Parameter(
    name="sccache-stats",
    env_var=SCCACHE_STATS_ENV_VAR,
    help=(
        "Query the sccache binary named by RUSTC_WRAPPER before the first "
        "cargo build and after every cargo package/publish invocation, and "
        "log one compiler-cache summary line per invocation (two per crate "
        "in a dry run). Skipped with a warning when RUSTC_WRAPPER does not "
        "name sccache."
    ),
)

SCCACHE_STATS_JSON_ENV_VAR = "LADING_SCCACHE_STATS_JSON"
SCCACHE_STATS_JSON_PARAMETER = Parameter(
    name="sccache-stats-json",
    env_var=SCCACHE_STATS_JSON_ENV_VAR,
    help=(
        "Write the compiler-cache statistics collected by --sccache-stats to "
        "this JSON file; implies --sccache-stats."
    ),
)

SUMMARY_JSON_ENV_VAR = "LADING_SUMMARY_JSON"
REQUIRE_TAG_PARAMETER = Parameter(
    name="require-tag",
    negative="no-require-tag",
    help=(
        "Verify release provenance before a live publish: the workspace "
        "declares the release version, the tag rendered from "
        "publish.provenance.tag_pattern exists locally at HEAD, and the same "
        "tag is on the configured remote at that commit. Overrides the "
        "publish.provenance.require_tag setting in either direction. A dry "
        "run never applies the check."
    ),
)

SUMMARY_JSON_PARAMETER = Parameter(
    name="summary-json",
    env_var=SUMMARY_JSON_ENV_VAR,
    help=(
        "Write the per-crate publish outcome summary to this JSON file. A "
        "relative path resolves against the workspace root."
    ),
)


EXPECT_DIGESTS_PARAMETER = Parameter(
    name="expect-digests",
    help=(
        "Compare crate archives with this sha256sum-format file "
        "('<64 hex digits>  <name>-<version>.crate' per line). Every "
        "publishable crate needs exactly one entry. A mismatch in the cargo "
        "package archive stops publication for that crate and all later "
        "crates. Cargo packages again during publish. Lading detects a mismatch "
        "in that archive only after a live upload. If the version is already "
        "published, Lading compares the archive on crates.io. Implies --locked "
        "for both Cargo commands and supports crates.io only. A relative path "
        "resolves against the workspace root."
    ),
)

RECORD_DIGESTS_PARAMETER = Parameter(
    name="record-digests",
    help=(
        "Stage the workspace as a publish does, package every publishable "
        "crate and write their SHA-256 digests to this file for "
        "--expect-digests. Nothing is published. Implies --locked and supports "
        "crates.io only. Cannot be combined with --live or --expect-digests. A "
        "relative path resolves against the workspace root."
    ),
)

CLEAN_LOCATION_PARAMETER = Parameter(
    name="location",
    help=(
        "Directory to search for leftover staging copies. Defaults to the "
        "system temporary directory, where a publish stages unless TMPDIR "
        "says otherwise."
    ),
)
CLEAN_REMOVE_PARAMETER = Parameter(
    name="remove",
    help=(
        "Delete what is found instead of only reporting it. Reporting is the "
        "default because this removes directories."
    ),
)


KEEP_STAGING_ENV_VAR = "LADING_KEEP_STAGING"
KEEP_STAGING_PARAMETER = Parameter(
    name="keep-staging",
    env_var=KEEP_STAGING_ENV_VAR,
    help=(
        "Keep the staged workspace copy after publication instead of removing "
        "it, and log where it is. The copy is the whole workspace plus its "
        "verify build, so it is tens of gigabytes; retain it only while "
        "debugging a staging problem."
    ),
)


@dc.dataclass(frozen=True, slots=True)
class BumpFlags:
    """The ``lading bump`` flags, flattened onto the command line by Cyclopts.

    Grouping the flags keeps the command signature to the version plus the
    workspace root while every field still surfaces as its own option, with
    its help text and negative form.

    Examples
    --------
    >>> BumpFlags().dry_run
    False
    >>> BumpFlags(diff=True).diff
    True
    >>> BumpFlags().rebuild_lockfiles is None
    True
    >>> BumpFlags().trust_workspace_cargo_config
    False
    >>> BumpFlags().trust_readme_formatter
    False
    """

    dry_run: typ.Annotated[bool, DRY_RUN_PARAMETER] = False
    diff: typ.Annotated[bool, DIFF_PARAMETER] = False
    rebuild_lockfiles: typ.Annotated[bool | None, REBUILD_LOCKFILES_PARAMETER] = None
    trust_workspace_cargo_config: typ.Annotated[
        bool, TRUST_WORKSPACE_CARGO_CONFIG_PARAMETER
    ] = False
    trust_readme_formatter: typ.Annotated[bool, TRUST_README_FORMATTER_PARAMETER] = (
        False
    )


@dc.dataclass(frozen=True, slots=True)
class PublishFlags:
    """The ``lading publish`` flags, flattened onto the command line by Cyclopts.

    Grouping the flags in one dataclass keeps the command's signature to the
    workspace root plus this bundle while every field still surfaces as its
    own option, with its help text, negative form, and environment default.

    Examples
    --------
    >>> PublishFlags().live
    False
    >>> PublishFlags(sccache_stats_json=Path("stats.json")).sccache_stats_json
    PosixPath('stats.json')
    >>> PublishFlags().skip_preflight is None
    True
    >>> PublishFlags().forbid_dirty is None
    True
    >>> PublishFlags().require_tag is None
    True
    >>> PublishFlags().keep_staging
    False
    >>> PublishFlags().expect_digests is None
    True
    >>> PublishFlags().record_digests is None
    True
    """

    forbid_dirty: typ.Annotated[bool | None, FORBID_DIRTY_PARAMETER] = None
    live: typ.Annotated[bool, LIVE_PARAMETER] = False
    allow_unpublished_workspace_deps: typ.Annotated[
        bool | None, ALLOW_UNPUBLISHED_WORKSPACE_DEPS_PARAMETER
    ] = None
    skip_preflight: typ.Annotated[bool | None, SKIP_PREFLIGHT_PARAMETER] = None
    sccache_stats: typ.Annotated[bool, SCCACHE_STATS_PARAMETER] = False
    sccache_stats_json: typ.Annotated[Path | None, SCCACHE_STATS_JSON_PARAMETER] = None
    keep_staging: typ.Annotated[bool, KEEP_STAGING_PARAMETER] = False
    summary_json: typ.Annotated[Path | None, SUMMARY_JSON_PARAMETER] = None
    expect_digests: typ.Annotated[Path | None, EXPECT_DIGESTS_PARAMETER] = None
    # Appended last so every existing positional caller keeps its field.
    require_tag: typ.Annotated[bool | None, REQUIRE_TAG_PARAMETER] = None
    record_digests: typ.Annotated[Path | None, RECORD_DIGESTS_PARAMETER] = None


# These aliases remain public for integrations that import CLI annotations.
# The CLI signatures deliberately spell out Annotated metadata inline because
# Cyclopts evaluates those annotations at runtime and does not unwrap PEP 695
# aliases when constructing its option parser.
type WorkspaceRootOption = typ.Annotated[Path, WORKSPACE_PARAMETER]
type VersionArgument = typ.Annotated[str, VERSION_PARAMETER]
type DryRunFlag = typ.Annotated[bool, DRY_RUN_PARAMETER]
type RebuildLockfilesFlag = typ.Annotated[bool, REBUILD_LOCKFILES_PARAMETER]
type LiveFlag = typ.Annotated[bool, LIVE_PARAMETER]
type ForbidDirtyFlag = typ.Annotated[bool | None, FORBID_DIRTY_PARAMETER]
type AllowUnpublishedWorkspaceDepsFlag = typ.Annotated[
    bool | None, ALLOW_UNPUBLISHED_WORKSPACE_DEPS_PARAMETER
]
type SkipPreflightFlag = typ.Annotated[bool | None, SKIP_PREFLIGHT_PARAMETER]
type SccacheStatsFlag = typ.Annotated[bool, SCCACHE_STATS_PARAMETER]
type SccacheStatsJsonOption = typ.Annotated[Path | None, SCCACHE_STATS_JSON_PARAMETER]
type SummaryJsonOption = typ.Annotated[Path | None, SUMMARY_JSON_PARAMETER]
type ExpectDigestsOption = typ.Annotated[Path | None, EXPECT_DIGESTS_PARAMETER]


__all__ = [
    "ALLOW_UNPUBLISHED_WORKSPACE_DEPS_PARAMETER",
    "DIFF_PARAMETER",
    "DRY_RUN_PARAMETER",
    "EXPECT_DIGESTS_PARAMETER",
    "FORBID_DIRTY_PARAMETER",
    "LIVE_PARAMETER",
    "REBUILD_LOCKFILES_PARAMETER",
    "REQUIRE_TAG_PARAMETER",
    "SCCACHE_STATS_ENV_VAR",
    "SCCACHE_STATS_JSON_ENV_VAR",
    "SCCACHE_STATS_JSON_PARAMETER",
    "SCCACHE_STATS_PARAMETER",
    "SKIP_PREFLIGHT_ENV_VAR",
    "SKIP_PREFLIGHT_PARAMETER",
    "SUMMARY_JSON_ENV_VAR",
    "SUMMARY_JSON_PARAMETER",
    "VERSION_PARAMETER",
    "WORKSPACE_PARAMETER",
    "WORKSPACE_ROOT_ENV_VAR",
    "WORKSPACE_ROOT_REQUIRED_MESSAGE",
    "AllowUnpublishedWorkspaceDepsFlag",
    "BumpFlags",
    "DryRunFlag",
    "ExpectDigestsOption",
    "ForbidDirtyFlag",
    "LiveFlag",
    "PublishFlags",
    "RebuildLockfilesFlag",
    "SccacheStatsFlag",
    "SccacheStatsJsonOption",
    "SkipPreflightFlag",
    "SummaryJsonOption",
    "VersionArgument",
    "WorkspaceRootOption",
]


# Filled by the entry point after parsing, never by an option on the command line.
PublishScope = typ.Annotated[SecretScope | None, Parameter(parse=False)]
