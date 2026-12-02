# Architectural decision record (ADR) 0017: Publish retained release candidates

## Status

Proposed. This record recommends a new candidate publication interface. It does
not supersede ADR-016 or change the existing `lading publish` command.

## Date

2026-12-02.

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

## Proposed direction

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

## Goals and non-goals

The goal is an admitted, resumable crates.io release whose transmitted and
verified bytes match its retained candidate. Version 1 supports individual
crate versions and leaves tag/version policy with the caller.

The decision does not introduce other registries, automatic new-crate
bootstrap, automatic yanking, binary distribution, cross-repository
transactions, or build attestations. It does not authorize any actual crate
publication.

## Migration plan

1. Ratify the candidate and report contracts, then deliver credential-free
   preparation and registry verification.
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

## Outstanding decisions

Acceptance requires agreement on the schema and CLI contracts, resource limits,
Cargo compatibility range, faithful Git-layout support, and producer-receipt
policy. The
[ratification gates](../release-candidates-design.md#12-decisions-and-ratification-gates)
define the decisions that roadmap task 6.1.1 must settle. This proposal does
not mark that task complete or claim implementation evidence.

[^1]: [ADR-016: Verify archives against caller-supplied digests before
    upload](adr-0016-verify-archives-against-expected-digests.md).

[^2]: GitHub
      [OpenID Connect reference](https://docs.github.com/en/actions/reference/security/oidc).
    The privilege conclusion follows from the documented job-level permission
    and token-request mechanism.

[^3]: GitHub
      [OIDC with reusable workflows](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-with-reusable-workflows)
    and crates.io [GitHub claim validation](https://github.com/rust-lang/crates.io/blob/f348ad4f1de25c06dd935f125b391e849bb49fd9/crates/crates_io_trustpub/src/github/claims.rs).
