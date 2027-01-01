# ADR-021: Record expected digests through publish staging

## Status

Accepted. `lading publish --record-digests` is the implementation.

## Date

2026-12-26

## Context and problem statement

[ADR-016](adr-0016-verify-archives-against-expected-digests.md) checks each
archive against a digest the caller recorded earlier, and left the recording to
a plain `cargo package` in the checkout. Lading packages a staged copy, and
since [#470](https://github.com/leynos/lading/issues/470) rewrites the manifest
of every crate that adopts the workspace README, so the two archives differ for
those crates and a correct release fails the check
([#472](https://github.com/leynos/lading/issues/472)).

## Decision drivers

- An unchanged commit must give matching digests.
- Recording runs in a job with no registry credential.
- A release raises the versions of crates that depend on each other, so none of
  those versions is on crates.io when the digests are recorded.

## Options considered

| Option                                 | Same staging as publish | Works for unreleased siblings | Verdict                 |
| -------------------------------------- | ----------------------- | ----------------------------- | ----------------------- |
| `publish --record-digests PATH`        | Yes                     | Yes                           | Chosen                  |
| New `lading package` command           | Yes                     | Yes                           | Repeats publish's flags |
| Write digests from an ordinary dry run | Yes                     | No                            | Packages crate by crate |
| Document a `--keep-staging` recipe     | By hand                 | No                            | Status quo              |

_Table 1: Ways of recording the digests a checked publish expects._

## Decision

`lading publish` accepts `--record-digests PATH`. The run is a dry run that
keeps everything up to and including the staged manifest rewrites, then
replaces the publication pipeline with one
`cargo package --locked --registry crates-io -p <crate>...` over the
publishable crates, and writes their SHA-256 digests in the format
`--expect-digests` reads.

- Packaging the crates together lets Cargo resolve a sibling from the archives
  it has just built. The lockfile inside a dependant's archive records that
  sibling's checksum, which matches the upload once the sibling is published.
- The file is written only when every archive has been hashed, by replacing the
  target in one step.
- The option excludes `--live` and `--expect-digests`, and applies the same
  crates.io-only refusals and token redaction as a checked publish.
- No existing option or default changes.

## Consequences and limitations

- Recording needs Cargo 1.90 or later, as checked publishing does.
- Digests match only between runs that share the commit, the publish
  configuration and the Cargo version.
- No `cargo publish --dry-run` runs while recording, so the outcome summary
  reports each crate as `not_attempted`.
- The verify build compiles every crate, as `cargo package` does.
