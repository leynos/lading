# Architectural decision record (ADR) 0017: Publish retained release candidates

## Status

Accepted, 2026-12-26. Retained release candidates are published as exact
archives through a versioned candidate contract: crates.io publication is
validated before any write, and independent verification is required for
finalization. This record does not supersede ADR-016 or change the existing
`lading publish` command.

The Cargo floor is tiered: 1.84.0 for single-crate release sets and 1.90.0 for
multi-crate release sets; see [Amendments](#amendments).

## Date

2026-12-02; accepted 2026-12-26.

## Context and problem statement

The existing digest-checked publisher packages with Cargo, compares the local
archive, and invokes `cargo publish`, which packages again. Its final archive
comparison follows the irreversible upload. ADR-016 deliberately deferred
uploading retained bytes directly because that approach requires
Cargo-compatible publication metadata.[^1]

Wireframe supplies a preparation, publication, independent verification, and
release-finalization topology. Netsuke supplies an uploader that submits a
retained archive. The proposed
[candidate design](../release-candidates-design.md#1-problem-and-inspected-baseline)
combines these boundaries and identifies the repository-specific assumptions
that a common implementation must remove.

GitHub grants OIDC capability to a job, so moving an authentication step later
does not isolate earlier candidate build code. A retained-archive publisher can
exclude Cargo and project executables from the entire privileged job. A
separate verifier can then assess public bytes and index readiness without a
credential.[^2]

## Decision drivers

- Publish the admitted archive without rebuilding it beside credentials.
- Preserve complete release-set validation and observable partial outcomes.
- Reuse one crate and registry policy across single-crate and multi-crate
  repositories.
- Keep GitHub identity exchange and artefact transport outside portable Lading.
- Preserve existing command behaviour while consumers adopt a new contract.

## Options considered

| Option                                                                     | Benefit                                            | Cost or limitation                                                                          |
| -------------------------------------------------------------------------- | -------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Retain `cargo publish` with expected digests                               | Reuses Cargo's metadata and existing command       | Rebuilds in the privileged job and detects its final archive mismatch after upload.         |
| Upload retained archives in repository scripts                             | Preserves exact bytes                              | Duplicates metadata, registry, and recovery policy across consumers.                        |
| Add candidate preparation, survey, publication, and verification to Lading | Preserves bytes and supplies one portable contract | Requires explicit metadata conformance, registry readiness, and partial-write recovery.     |
| Put all release authority in one shared workflow                           | Centralizes workflow text                          | Obscures consumer-specific admission unless callers still declare and enforce their policy. |

_Table 1: Publication boundary alternatives._

## Decision outcome

Introduce a versioned candidate manifest and exact retained archives. Implement
`lading candidate prepare`, `survey`, `publish`, and `verify` as the interface
specified in the [candidate design](../release-candidates-design.md). Require
strict operation reports and independently supplied expected source and content
identity for admitted publication.

Lading owns archive validation, Cargo metadata compatibility, publication
order, registry observations, exact-byte upload, and recovery. `shared-actions`
owns the pinned installation, GitHub artefact receipt, OIDC exchange, and
job-output translation. The consumer repository owns its trigger, protected
environment, permissions, provenance policy, and release-finalization decision.

Keep the privileged publisher job in the consumer workflow and supply its
implementation through a pinned composite. This is an audit and responsibility
choice. Current crates.io matches the caller workflow identity and does not
categorically forbid reusable publishing workflows; the design must not depend
on such a restriction.[^3]

### 6.1.1 decisions (recorded 2026-12-22; accepted 2026-12-26)

- **Candidate and reports.** Candidate schema v1 targets crates.io, records a
  version per crate for single-crate and ordinary or virtual multi-crate
  workspaces, and leaves tag mapping and lockstep policy to the caller. Readers
  reject unknown schema versions, unknown fields, duplicate keys, empty or
  duplicate release sets, and unsafe, extra, missing, or non-regular files.
  `schema_version` increments for field or mandatory semantic changes
  independently of tool releases. The design §4.2 and §8 resource limits,
  command deadlines including cleanup, durable reports outside the candidate,
  and exit statuses (0 for a completed contract, including survey refusal; 1
  for policy or operational failure; 2 for invalid input) are ratified as
  written.
- **Cargo floor and graph.** Cargo 1.90.0 is the exact minimum supported
  toolchain; 1.90.0 through 1.100.1 are the tested supported versions, and a
  newer toolchain needs renewed conformance evidence. Multi-package publishing
  was stabilized in Cargo 1.90.0, and the recorded witness verified two
  unpublished sibling crates on it. Renamed, optional, build, and
  target-specific dependencies are publication edges regardless of the runner
  platform or feature selection; a versioned development dependency is an edge
  while a path-only development dependency is stripped; a non-development path
  dependency without a version fails before packaging. A complete, acyclic
  sibling order satisfying those edges is required, including for explicit
  lists.
- **Metadata conformance.** The 6.3.1 gate compares metadata derived from the
  exact packaged root manifest and packaged README with Cargo submissions
  captured at a fixture registry for each supported Cargo version. Differences
  are permitted only when enumerated as normalization; unsupported metadata
  fails before authentication, and validation repeats before writes.
- **Source and authority.** Version 1 reconstructs an ordinary Git root
  self-containedly and refuses linked worktrees, nested workspaces, and any
  layout without self-contained reconstruction before packaging. Lading owns
  portable validation, ordering, registry observation, upload, and recovery;
  `shared-actions` owns pinned installation, transport, receipt validation,
  OpenID Connect (OIDC) exchange, and output translation. The producer receipt
  binds repository, commit, workflow, run, producer attempt, immutable artefact
  ID, and candidate digest independently. Callers own triggers, checks, tag
  rules, protected environments, permissions, serialization, smoke tests, and
  finalization, and keep candidate code, Cargo, build hooks, and credential
  providers out of the entire OIDC-capable publishing job.

## Goals and non-goals

The goal is an admitted, resumable crates.io release whose transmitted and
verified bytes match its retained candidate. Version 1 supports individual
crate versions and leaves tag/version policy with the caller.

The decision does not introduce other registries, automatic new-crate
bootstrap, automatic yanking, binary distribution, cross-repository
transactions, or build attestations. It does not authorize any actual crate
publication.

## Migration plan

1. Ratify the candidate and report contracts (done 2026-12-26), then deliver
   credential-free preparation and registry verification.
2. Prove Cargo metadata conformance and single-crate exact-byte publication
   before extending the publisher to resumable dependency trains.
3. Publish an installable Lading beta with compatibility guidance, then add
   shared wrappers and migrate Wireframe followed by Netsuke's crate lane.

[Roadmap phase 6](../roadmap.md#6-retained-release-candidates-and-trusted-publishing)
contains the task dependencies and acceptance criteria. Existing
digest-checked Cargo publication remains available throughout migration.

## Known risks and limitations

Reimplementing the upload metadata contract can diverge from Cargo. Captured
Cargo payloads, a fixture registry, and a declared toolchain compatibility
range must establish conformance before live adoption. Whole-set surveys reduce
avoidable partial releases but cannot make multiple crate uploads transactional.

Candidate hashes establish integrity, not honest production. Workflow admission
must bind the candidate to an independently expected producer. Short-lived
credentials reduce exposure, but trusted runner and release-tool compromise
remain outside the guarantee. The design's
[verification section](../release-candidates-design.md#11-verification) states
the limits of each proposed proof.

## Remaining downstream gates

The
[ratification gates](../release-candidates-design.md#12-decisions-and-ratification-gates)
for candidate schema and CLI contracts, resource limits, the Cargo
compatibility range, Git-layout support, and producer-receipt policy were
settled by the 6.1.1 decision recorded above. This record authorizes no
implementation or publication: the phase 6 tasks remain the work that must
deliver and verify the contract, including the Cargo metadata conformance gate,
the exact-archive transport, and the shared-action and adopter migrations.

## Amendments

### 2026-12-26: Tiered Cargo floor for single-crate and multi-crate release sets

On 2026-12-26 at 00:49 UTC the owner answered "Accept with changes" to
acceptance of ADR-017, and at 00:55 UTC named the change: "Cargo baseline
tiered floor — 1.84 for single crate publication, 1.90 for workspace
publication". It replaces the "Cargo floor and graph" bullet above:

- **Single-crate release sets** use Cargo 1.84.0 through 1.100.1. Cargo 1.84.0
  always publishes the lockfile; 1.83.0 omitted it for a library-only crate.
  Because `cargo package --registry` is unstable before 1.90.0 (Cargo issue
  #13947), preparation confines the registry with
  `--config 'registry.default="crates-io"'`, which overrides ambient and
  configuration-file defaults on 1.84.0–1.100.1. Cargo 1.89.0 does not enforce
  an excluding `package.publish` list under that default (1.84.0–1.88.0 and
  1.90.0 fail closed), so Lading rejects it independently. Cargo 1.84.0 orders
  the normalized manifest's `[lib]` before `[features]`; 1.85.0 onwards reverse
  it, an enumerated normalization for the metadata gate.
- **Multi-crate release sets** use Cargo 1.90.0 through 1.100.1. Multi-package
  publishing was stabilized in Cargo 1.90.0, and the sibling witness fails on
  1.84.0–1.89.0 with `no matching package named ... found`. The dependency
  graph and sibling-order rules are unchanged.

The 27-toolchain witness (1.84.0–1.100.1) and its hashes are recorded in design
§5 and the 6.1.1 ExecPlan.

[^1]: [ADR-016: Verify archives against caller-supplied digests before
    upload](adr-0016-verify-archives-against-expected-digests.md).

[^2]: GitHub
      [OpenID Connect reference](https://docs.github.com/en/actions/reference/security/oidc).
    The privilege conclusion follows from the documented job-level permission
    and token-request mechanism.

[^3]: GitHub
      [OIDC with reusable workflows](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-with-reusable-workflows)
    and crates.io [GitHub claim validation](https://github.com/rust-lang/crates.io/blob/f348ad4f1de25c06dd935f125b391e849bb49fd9/crates/crates_io_trustpub/src/github/claims.rs).
