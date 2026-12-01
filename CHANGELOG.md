# Changelog

All notable changes to `lading` are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and `lading` follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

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
  summary, and the `publish.archive_check` metric counts them. Only crates.io
  is supported, and a default registry set in Cargo configuration, at the
  checkout or the staged paths, is refused. The archive
  `cargo publish --dry-run` packages is compared too, and exact registry token
  values (from the environment, pre-flight overrides and Cargo's credentials
  file) are hidden from what lading shows (never from what it parses), at the
  log handlers, the error printer and the exceptions leaving a digest-checked
  run as well as where messages are built
  ([#419](https://github.com/leynos/lading/issues/419); [ADR-015](docs/adrs/adr-0015-verify-archives-against-expected-digests.md)).
- `WorkspaceCrate.registries` carries the registries named by a manifest's
  `publish` key, or `None` when the key does not restrict them.
