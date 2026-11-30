# Architectural decision record (ADR) 0013: Check live publish registry credentials before the pre-flight

## Status

Accepted. The live publish command resolves Cargo's registry credentials before
its pre-flight, reports the source and effective `CARGO_HOME`, and fails only
when no credential source can be found. The check is a pure query, runs only
for live publication, and records a bounded metric.

## Date

2026-11-30.

## Context and problem statement

`lading publish --live` rebuilds and retests the workspace, stages a copy, and
packages the first crate before its first `cargo publish`. If Cargo cannot find
a registry token, that publish fails with the bare diagnostic:

```plaintext
error: no token found, please run `cargo login`
```

The failure arrives after minutes of work, and nothing in lading's output says
which Cargo home or credential source Cargo used. Issue #376 records a release
that failed this way from a shell whose `CARGO_HOME` pointed at a shared build
cache while the token sat in `~/.cargo/credentials.toml`.

Cargo resolves credentials from several sources with documented precedence:
environment variables, the credentials file in the Cargo home, configuration
files discovered from the command's working directory upwards, and credential
providers. A publish-time check must predict that resolution without invoking
an arbitrary provider, without retaining a secret, and without failing a run
Cargo itself would have accepted.

## Decision drivers

- A missing credential must fail before any pre-flight, staging, or packaging
  work, and the failure must name the sources checked and the effective
  `CARGO_HOME`.
- A successful live publish must log the credential source without printing
  the token.
- Dry runs must keep their current behaviour and record no credential metric.
- The check must follow Cargo's documented resolution order closely enough to
  avoid false failures.
- The resolver must be a pure query, testable without a Cargo subprocess.

## Decision

### Placement

The credential subsystem lives in the publish command layer: `lading/config.py`
owns lading's own configuration and `lading/workspace/` owns metadata models.
It is split by responsibility so each module stays close to the repository's
400-line guideline:

- `publish_cargo_files.py` discovers and parses the Cargo configuration and
  credentials files.
- `publish_cargo_config.py` merges the layers and resolves the default
  registry and provider chain.
- `publish_credential_model.py` holds the closed enumerations and frozen
  result types; it imports the file-derived value types from
  `publish_cargo_model.py` rather than the discovery layer.
- `publish_credential_checks.py` decides one registry's outcome.
- `publish_credentials.py` exposes the pure query and applies logging,
  metrics, and the failure.

Reading is reusable by the late publish hint without importing orchestration,
and the public surface remains small.

### Check only live publication, before the pre-flight

`publish.run` calls `ensure_publish_credentials` immediately after option
validation and configuration resolution, and immediately before
`_run_preflight_checks`, when and only when `options.live` is true. The
existing rejection of `--live` with `--allow-unpublished-workspace-deps`
retains its precedence. `--skip-preflight` does not bypass the check: it
suppresses repeated builds, not the proof that publication can authenticate.

### A conservative, three-way result

Each target registry resolves to one of five outcomes:

- `found`: a non-empty token exists in the environment, the credentials file,
  or Cargo configuration.
- `missing`: every checkable source is provably empty and no provider remains
  that Cargo could try.
- `indeterminate`: no token was found and a relevant file could not be read or
  parsed; the run warns and continues.
- `provider-deferred`: a credential provider other than `cargo:token` would be
  tried first, or a later provider could still supply a token; the run logs the
  provider's identifier and continues without invoking it.
- `not-applicable`: the workspace graph has no publishable crate.

Only `missing` fails the run. A file that cannot be read is treated as possibly
holding a token rather than as absent, so an unreadable home never turns into a
false failure.

### Provider deferral

Cargo tries providers from the end of `registry.global-credential-providers`,
and a registry-specific `credential-provider` replaces that list. The resolver
reproduces that order, resolves `[credential-alias]` entries once (honouring a
`CARGO_CREDENTIAL_ALIAS_<NAME>` override and never replacing a built-in
provider), resolves the registry name Cargo reads credentials under by matching
the target's index URL, and recognizes only `cargo:token` as checkable. Any
other provider is reported by identifier and deferred to Cargo, because
invoking an arbitrary executable is neither side-effect free nor reliably
available during a pre-flight. Arguments are never retained or logged.

### Token sources and ordering

Under `cargo:token`, the resolver checks:

1. `CARGO_REGISTRY_TOKEN` for crates.io, or
   `CARGO_REGISTRIES_<NORMALIZED>_TOKEN` for a named registry.
2. `$CARGO_HOME/credentials` or `credentials.toml`, preferring the
   extensionless legacy file. crates.io tokens live under `[registry] token`;
   named registries under `[registries.<name>] token`. A legacy top-level
   `token` counts as the crates.io token when the file has no `registry` table,
   matching Cargo's backwards-compatibility migration.
3. Cargo configuration files, discovered separately for each publishable
   crate from its own directory upwards, with the staging parent read below the
   staged workspace, and the Cargo home lowest, for the same token keys.

Environment variables override configuration files. Deeper configuration
directories take precedence, and the Cargo home has the lowest priority.
Registry names are upper-cased with dashes and dots replaced by underscores for
environment variable names.

### Reporting and failure text

A successful check logs the source description and the effective `CARGO_HOME`
at INFO. The token value is discarded while parsing and never reaches a log
record, exception message, metric label, or returned field. The failure message
names every missing registry, every checked source with its state, the effective
`CARGO_HOME`, and the `cargo login`/environment variable/`credentials.toml`
remediation for each registry. When crates disagree, it names the failing crate
and lists only that crate's sources.

### Metric

`publish.credentials.check` counts one per checked registry. Its labels are
`outcome` and `source`, both values from closed string enumerations. Registry
names, paths, provider names, and token values are never labels, so the label
set cannot grow with workspace content.

## Known risks and limitations

- **Configuration created between check and publish.** Cargo discovers
  `.cargo` configuration from the staged crate directory. The check reads each
  publishable crate's chain and the staging parent (the build directory, or the
  system temporary directory when none is configured). A configuration file
  created in those trees after the check runs cannot be predicted; the late
  publish hint covers that residue.
- **Relative `CARGO_HOME`.** Cargo joins a relative `CARGO_HOME` to each
  command's working directory, which during publication is the staged crate
  directory. The check resolves it against that crate's directory, but the
  staged contents below it cannot be proved absent before staging. A file-based
  result from that home therefore yields `indeterminate`, warns, and continues
  rather than failing, including when the source-side file holds a token that
  the staged copy will not; the late publish hint reports the staged
  resolution. The user guide recommends an absolute `CARGO_HOME`.
- **Provider invocation.** A non-token provider is never run, so its ability to
  supply a token is unknown. That uncertainty is reported as
  `provider-deferred`, not as success.
- **Ambiguous registry index.** Cargo discovers a registry's credential name
  by matching the target's index URL, preferring
  `CARGO_REGISTRIES_<NAME>_INDEX` entries over `registries.<name>.index`
  entries. A match in either group is not an error; only two names that share a
  URL within the group Cargo consults is. The check resolves the name the same
  way but, on that tie, keeps the publication name rather than selecting one:
  guessing could report a token Cargo will not read, and Cargo fails such a
  configuration anyway.
- **Configuration serialization.** The reader tolerates a non-string entry in
  a provider list or alias table by ignoring it. A configuration Cargo itself
  would reject therefore reads as a smaller provider set rather than as a
  malformed file.

## Alternatives considered

- **Let Cargo fail and improve the error.** Rejected: it keeps the wasted
  pre-flight and cannot report the source because the failure surfaces only
  after staging.
- **Invoke `cargo publish --dry-run` first.** Rejected: it is the expensive
  operation the pre-flight exists to prepare, and a dry run still packages.
- **Probe with a credential provider subprocess.** Rejected: it executes
  arbitrary configured programs during a query and may prompt or block.
- **Treat any uncertainty as missing.** Rejected: a false failure blocks a
  publication Cargo would have completed, including one whose token comes from
  a system keyring.

## Consequences

- Live publishes gain a small, read-only check before the pre-flight and one
  INFO line on success.
- Dry runs are unchanged in behaviour and metrics.
- The `publish.credentials.check` series is available for dashboards and
  alerts without high-cardinality labels.
- A late `no token found` failure still carries the effective `CARGO_HOME`
  and remediation, covering the cases the early check could not decide.
