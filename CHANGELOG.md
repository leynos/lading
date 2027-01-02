# Changelog

All notable changes to `lading` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and `lading` follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `lading publish --record-digests PATH` stages the workspace as a publish does,
  packages every publishable crate and writes the file `--expect-digests`
  reads, so recording and checking build the same bytes. The documented two-job
  workflow uses it, and keeps the file outside the publishing checkout.[^1][^2]

- `[bump.readme].format_command` runs a formatter on each README that
  `lading bump` adopts, on a temporary copy, so a formatted copy stays current
  on the next bump. The program comes from `lading.toml`, so `bump` refuses to
  run, dry runs included, until it is allowed with
  `--trust-readme-formatter`.[^3]

- `lading bump` lists the previous-version references its documentation pass
  leaves behind, as `path:line` under
  `Remaining references to <version> (review by hand):`, in live and dry runs.
  A reference is a whole-token match of the bare or `v`-prefixed version; a
  `<!-- lading: no-bump -->` marker on the line, alone on the line above it, or
  above a fenced block acknowledges it and removes it from the list. The
  no-diff sentence now reads
  `No TOML fence or Cargo command needed updating in N documentation file(s).`
  instead of `No documentation changes.`, and a same-version re-run states how
  many documentation files the pass examined and whether lockfile regeneration
  ran, was skipped, or was disabled
  ([#452](https://github.com/leynos/lading/issues/452); [ADR-018](docs/adrs/adr-0018-report-documentation-references-left-behind.md)).

- `lading publish --expect-digests PATH` compares each archive with the
  SHA-256 digests in a `sha256sum`-format file. A mismatch in a `cargo package`
  archive stops publication for that crate and all later crates. An earlier
  crate may already have been uploaded in a live run. `cargo publish` packages
  again, and Lading detects a mismatch in that archive only after the upload.
  Lading validates the digest file against the publish plan before staging. It
  compares already-published versions with the archives on crates.io, skips
  identical versions, and reports conflicts for differing archives. Both cargo
  commands run with `--locked --registry crates-io`, and workspace discovery
  with `--locked`; per-crate outcomes appear in the log and the publish
  summary, and the `publish.archive_check` metric counts them. Lading refuses a
  default registry other than crates.io at the checkout or staged paths. The
  archive `cargo publish --dry-run` packages is compared too, and exact
  registry token values (from the environment, pre-flight overrides and Cargo's
  credentials file) are hidden from what lading shows (never from what it
  parses), at the log handlers, the error printer and the exceptions leaving a
  digest-checked run as well as where messages are built
  ([#419](https://github.com/leynos/lading/issues/419); [ADR-016](docs/adrs/adr-0016-verify-archives-against-expected-digests.md)).
- `WorkspaceCrate.publish_registries` carries the registries named by a
  manifest's `publish` key, or `None` when the key does not restrict them.

- `lading bump --dry-run --diff` shows what would change inside each
  documentation file.[^4]
- `bump.documentation.command_languages` opts fence languages into rewriting of
  Cargo install commands.[^5]
- `bump.documentation.exclude` globs and the `<!-- lading: no-bump -->` fence
  marker keep chosen documentation at its published versions.[^6]
- `[[bump.manifest_rewrites]]` updates configured manifests that are not
  workspace members.[^7]
- `publish.stage_exclude` leaves configured paths out of the staged copy. The
  default is `[".git"]`, and a configured list replaces it.[^8]
- `lading publish` reports each crate's version and outcome in logs and
  metrics, and `--summary-json PATH` writes them to a file.[^9]
- A live publish checks registry credentials before the pre-flight.[^10]
- `--require-tag`, or `publish.provenance.require_tag`, verifies release
  provenance before a live publish.[^11]

### Changed

- **Breaking:** `lading bump` now confines the Cargo configuration a release
  may load. By default it refuses to run `cargo metadata` and `cargo update`
  under a workspace-root `.cargo/config.toml`, any configuration in an ancestor
  directory or `/etc/cargo/config.toml`, and runs every bump-owned Cargo
  command with a private `CARGO_HOME` and temporary directory, a
  checkout-filtered `PATH`, and no inherited Cargo, Rust-wrapper,
  registry-token, or Git variables — the one exception being
  `CARGO_NET_OFFLINE`, which is preserved so an operator who asked for an
  offline run keeps that policy. A reviewed workspace configuration is loaded
  only with the new `--trust-workspace-cargo-config` flag, which cannot be set
  from `lading.toml` or the environment. See the
  [v0.6.0 migration guide](docs/v0-6-0-migration-guide.md).[^12]

- `lading bump` reports a git-tracked `Cargo.lock` beside a workspace member
  instead of leaving it silently stale. Cargo reads the outer workspace
  lockfile for a member manifest, so the member's own file is not regenerated;
  the result body now names it as not regenerated, and says which lockfile
  Cargo reads instead. The users' guide sentence describing automatic lockfile
  refresh now matches this behaviour.[^13]

- **Breaking:** `lading publish --live` now requires a clean working tree;
  `--no-forbid-dirty` opts out. Dry runs still allow a dirty tree.[^14]
- The documentation pass changes a package version only for a crate being
  bumped.[^15]
- The documentation pass also covers `[workspace.*]` and `[target.*]` dependency
  tables.[^16]
- The documentation pass identifies a renamed dependency by its `package`
  field.[^17]
- Lading runs commands through Cuprum `0.2.0b3`.[^18]

### Fixed

- `lading publish` sends crates.io the README a crate adopted rather than the
  workspace README. In the staged copy only, an inherited `readme` key becomes
  `readme = "README.md"`, and staging fails when the adopted copy is
  missing.[^19]
- `lading bump` leaves a member's inherited version
  (`version.workspace = true` or `version = { workspace = true }`) in place
  instead of replacing it with a literal, and no longer lists that manifest as
  updated unless something else in it changes.[^20]

[^1]: [leynos/lading#472](https://github.com/leynos/lading/issues/472).
[^2]: [ADR-021](docs/adrs/adr-0021-record-digests-through-publish-staging.md).
[^3]: [leynos/lading#469](https://github.com/leynos/lading/issues/469).
[^4]: [leynos/lading#373](https://github.com/leynos/lading/issues/373).
[^5]: [leynos/lading#371](https://github.com/leynos/lading/issues/371).
[^6]: [leynos/lading#372](https://github.com/leynos/lading/issues/372).
[^7]: [leynos/lading#260](https://github.com/leynos/lading/issues/260).
[^8]: [leynos/lading#262](https://github.com/leynos/lading/issues/262).
[^9]: [leynos/lading#380](https://github.com/leynos/lading/issues/380).
[^10]: [leynos/lading#376](https://github.com/leynos/lading/issues/376).
[^11]: [leynos/lading#379](https://github.com/leynos/lading/issues/379).
[^12]: [leynos/lading#438](https://github.com/leynos/lading/issues/438).
[^13]: [leynos/lading#451](https://github.com/leynos/lading/issues/451).
[^14]: [leynos/lading#378](https://github.com/leynos/lading/issues/378).
[^15]: [leynos/lading#368](https://github.com/leynos/lading/issues/368).
[^16]: [leynos/lading#370](https://github.com/leynos/lading/issues/370).
[^17]: [leynos/lading#369](https://github.com/leynos/lading/issues/369).
[^18]: [leynos/lading#450](https://github.com/leynos/lading/issues/450).
[^19]: [leynos/lading#470](https://github.com/leynos/lading/issues/470).
[^20]: [leynos/lading#468](https://github.com/leynos/lading/issues/468).
