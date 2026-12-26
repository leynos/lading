# Release candidates and trusted publishing design

Status: Accepted 2026-12-22 for the candidate contract; amended 2026-12-26 for
the tiered Cargo floor; no candidate command or shared action in this document
exists in the inspected Lading baseline.\
Date: 2026-12-22; amended 2026-12-26.\
Audience: Lading implementers, release maintainers, and `shared-actions`
maintainers.\
Scope: retained Rust crate candidates and their publication to crates.io.\
Authority: accepted
[ADR-016](adrs/adr-0016-verify-archives-against-expected-digests.md) continues
to govern `lading publish --expect-digests`.
[Accepted ADR-017](adrs/adr-0017-publish-retained-release-candidates.md)
records the new publication boundary.
[Roadmap phase 6](roadmap.md#6-retained-release-candidates-and-trusted-publishing)
tracks delivery; this design does not mark that work complete.

## 1. Problem and inspected baseline

A release must publish the crate archives that its preparation job checked.
Rebuilding beside a registry credential leaves two avoidable problems: build
code runs with publication authority, and the rebuilt archive can differ from
the reviewed candidate. Lading should make retained archives the input to
publication and make the resulting registry evidence a separate output.

The inspected baseline is Lading commit
`a6877a59f9d59afe0560cee92437edc29ac08c55`. It already accepts
`--expect-digests`, uses locked Cargo operations in that mode, compares
existing public archives, and checks local archives before and after
`cargo publish`. The last check hashes the archive Cargo wrote locally after
uploading; it does not download the fresh public upload. ADR-016 explicitly
defers direct upload of the checked archive.[^1]

`--summary-json` also already exists. Its version 1 records Cargo phase
outcomes and overall status, but not structured digest verdicts. Lading writes
it on a best-effort basis. A crate can have outcome `published` while the run
fails its later archive comparison. These are useful diagnostics, not a
release-admission certificate.[^2]

Two consuming repositories supply complementary prior art:

- Wireframe separates credential-free preparation, a local publishing job,
  independent registry verification, a consumer build, and GitHub release
  creation. Its publisher still invokes Lading's Cargo-based path.[^3]
- Netsuke validates a retained crate, surveys registry state, exchanges an
  OpenID Connect (OIDC) identity, uploads the retained archive, and verifies
  the public bytes. Its binary distribution and release-admission machinery
  serve additional product requirements.[^4]

The design combines Wireframe's job boundaries with Netsuke's retained-byte
publication, while moving Rust packaging and registry policy into Lading.
Repository-specific Python copies should disappear as the common contracts
become available. Binary packaging remains an optional consumer concern.

## 2. Scope, terminology, and invariants

### 2.1. Terms and scope

| Term                 | Meaning                                                                                                                         |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| Candidate            | A versioned manifest and the exact `.crate` archives it names.                                                                  |
| Candidate digest     | SHA-256 of the retained `candidate.json` bytes. It identifies the archive inventory through the manifest's per-archive digests. |
| Release set          | The complete set of crate names and versions in one candidate.                                                                  |
| Survey               | A credential-free observation of every release-set version before publication.                                                  |
| Producer receipt     | GitHub-specific evidence identifying the producing repository, commit, workflow run, attempt, and immutable artefact.           |
| Admission            | A caller's decision that a particular candidate and producer may enter its privileged publishing job.                           |
| Verified publication | Public archive bytes and index checksum match the candidate, and the observed version is not yanked.                            |

_Table 1: Normative terms._

Version 1 targets crates.io and records a version for each crate. It supports
single-crate and multi-crate workspaces, including virtual workspace roots.
Lockstep versions are a caller policy, not a universal Rust workspace rule. The
caller supplies its tag-to-release-set policy explicitly. Ratified 2026-12-22 by
[ADR-017](adrs/adr-0017-publish-retained-release-candidates.md) for roadmap
task 6.1.1.

Alternative registries, automatic crate creation, automatic yanking or
unyanking, version bumping, binary installers, release-note generation, and
cryptographic build attestations fall outside this contract. Candidate hashes
establish content integrity. They do not prove that an honest build produced
the contents or replace the workflow's admission decision.

### 2.2. Required invariants

1. **Exact bytes:** the publisher sends the retained archive that matches the
   admitted digest. It never runs Cargo to recreate it.
2. **Privilege separation:** candidate source code, build scripts, Makefile
   targets, and arbitrary credential providers never run in an OIDC-capable
   publishing job, including before the explicit authentication step.
3. **Complete pre-write validation:** the publisher validates the complete
   inventory and surveys the entire release set before its first upload. A
   later crate's known conflict blocks an earlier crate's upload.
4. **Conservative uncertainty:** unavailable, contradictory, or malformed
   registry evidence never becomes absence or success.
5. **Resumption by observation:** a rerun reconciles the same candidate against
   current registry state. Matching existing versions require verification;
   local progress files cannot authorize a skip.
6. **Independent completion:** upload acceptance, public-byte verification,
   index readiness, and consumer validation remain separate observations.
7. **Required evidence:** candidate commands fail when they cannot persist
   their required report. A missing or invalid report blocks release
   finalization, including after an upload has already taken effect.

These invariants assume the runner, pinned release tooling, and admitted
workflow remain trusted. A compromised runner or an authorized maintainer who
changes both the candidate and admission policy exceeds this design's
protection. Registry owners can still yank versions after verification.

## 3. Architecture and trust boundaries

The consumer repository declares release authority. Lading evaluates candidate
and registry policy; `shared-actions` transports artefacts, invokes Lading,
exchanges OIDC identity, and translates reports into GitHub outputs.

| Stage    | Location and authority                                                                               | Inputs and result                                                                                                   |
| -------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| Prepare  | Shared reusable workflow; repository content read access, no OIDC or registry credential             | Check out the selected commit, run builds, retain the candidate, and emit its digest and producer receipt.          |
| Admit    | Consumer workflow and protected environment                                                          | Check event, tag, source policy, producer receipt, and required preparation evidence before scheduling publication. |
| Publish  | Consumer-declared job using a pinned shared composite; `id-token: write`, no repository write access | Validate and survey again; authenticate only if uploads remain; send retained archives and record the result.       |
| Verify   | Shared reusable workflow; no OIDC or registry credential                                             | Download public archives, inspect index state, and run the consumer's smoke profile in a disposable checkout.       |
| Finalize | Separate consumer job; `contents: write`, no OIDC                                                    | Require complete verification, reconcile an existing GitHub release, then create or finalize the release.           |

_Table 2: Job boundaries and the authority each stage needs._

An artefact crosses from a build-capable job into a publication-capable job as
data. The publisher does not check out the candidate repository. Its executable
code comes from a reviewed, commit-pinned action and a locked Lading
installation. Composite helpers resolve relative to the action's own location,
not the consumer checkout. Any tool installation in that job is itself trusted
privileged execution.

GitHub grants `id-token: write` at job or workflow scope. Delaying
`crates-io-auth-action` therefore does not isolate earlier arbitrary steps:
those steps can request an OIDC token themselves. This is why the whole
publisher job excludes candidate-defined execution.[^5]

The local job is a policy choice, not a crates.io restriction on reusable
workflows. Current crates.io code matches the caller's `workflow_ref`; GitHub
also exposes `job_workflow_ref` for the called workflow. The inspected
crates.io implementation does not require that latter claim. Keeping the job
local makes its environment, permissions, and admission conditions visible
beside the repository's release trigger.[^6]

## 4. Candidate v1

### 4.1. Files and identity

A candidate directory contains exactly `candidate.json` and
`archives/<name>-<version>.crate` for each manifest entry. Reports and GitHub
producer receipts travel separately: neither may introduce files or executable
paths into the candidate. The format carries no token, credential file,
checkout path, executable hook, or caller-selected upload endpoint.

`prepare` serializes UTF-8 JSON with sorted object keys, compact separators,
and one trailing newline. Array order is significant. The candidate digest
covers those exact bytes; readers hash before parsing and do not reserialize to
calculate identity. The manifest does not contain its own digest. Shared
workflows carry that digest through trusted job outputs, independently of the
downloaded bundle, avoiding a circular identity or a self-authorizing checksum.

The following expanded specimen illustrates the fields; its versions, toolchain
strings, and repeated-digit hashes are examples, not evidence for a real
Wireframe release. Actual serialization uses the compact form above.

```json
{
  "schema_version": 1,
  "registry": "crates-io",
  "intent": "release",
  "source": {
    "repository": "leynos/wireframe",
    "commit": "1111111111111111111111111111111111111111",
    "tag": "v0.1.0",
    "workspace_path": "."
  },
  "toolchain": {
    "lading": "example-build",
    "cargo": "example-toolchain",
    "rustc": "example-toolchain"
  },
  "inputs": {
    "config_sha256": "2222222222222222222222222222222222222222222222222222222222222222",
    "lockfiles": [
      {
        "path": "Cargo.lock",
        "sha256": "3333333333333333333333333333333333333333333333333333333333333333"
      }
    ]
  },
  "crates": [
    {
      "name": "wireframe",
      "version": "0.1.0",
      "archive": "wireframe-0.1.0.crate",
      "sha256": "4444444444444444444444444444444444444444444444444444444444444444",
      "publish_after": [],
      "verification": "verified"
    },
    {
      "name": "wireframe_testing",
      "version": "0.1.0",
      "archive": "wireframe_testing-0.1.0.crate",
      "sha256": "5555555555555555555555555555555555555555555555555555555555555555",
      "publish_after": ["wireframe"],
      "verification": "verified"
    }
  ]
}
```

`crates` is the proposed publication order. Each name occurs once;
`publish_after` names in-set predecessors whose selected versions satisfy the
packaged dependency requirements. The preparation step derives those edges from
Cargo's publication semantics and the normalized packaged manifests. It does
not infer them from directory order. The publisher independently checks the
graph against those manifests before trusting the supplied order.

`inputs.config_sha256` hashes a documented canonical representation of the
resolved configuration, including defaults, rather than requiring a physical
configuration file. Lockfile paths are relative to the recorded workspace.
Toolchain strings record actual invocation versions. Release preparation must
identify an installed Lading version or immutable source revision; the example
strings above deliberately do not satisfy that admission rule.

### 4.2. Validation and evolution

Version 1 rejects unknown schema versions, unknown fields, duplicate JSON keys,
empty release sets, duplicate crate names, invalid Cargo names or versions,
malformed hashes, missing or extra archives, and graph cycles. `archive` must
equal the derived basename; readers never interpret it as an arbitrary path.
Workspace and lockfile paths must be normalized relative paths without parent
traversal. No candidate file may be a symlink, hard-link alias, directory in
place of a file, or special file.

Archive inspection streams tar entries without extracting them into the
checkout. It rejects duplicate member paths, unsafe paths, and link or device
entries. It locates the manifest at exactly `<name>-<version>/Cargo.toml`;
fixture manifests elsewhere in the archive are ordinary package content.
Netsuke's current suffix-based manifest selection must not become the generic
rule.[^7]

| Resource                          | Ratified v1 limit                                                     | Exhaustion behaviour                            |
| --------------------------------- | --------------------------------------------------------------------- | ----------------------------------------------- |
| Candidate manifest                | 1 MiB; 1–256 crates                                                   | Reject before registry access.                  |
| Retained archive                  | 512 MiB compressed; 4 GiB expanded; 100,000 entries                   | Stop inspection and reject the candidate.       |
| Manifest and README metadata      | 16 MiB combined per crate                                             | Reject before authentication.                   |
| Registry observation              | 180 seconds per crate, bounded by the remaining command deadline      | Record unavailable evidence and stop admission. |
| Authenticated publication session | 1,200 seconds, including upload, reconciliation, and dependency waits | Stop new uploads and report unfinished work.    |

_Table 3: Ratified v1 resource limits._

The implementation streams uploads and downloads, bounds response bodies, and
checks elapsed time while reading and writing. It also bounds temporary disk
usage by the admitted inventory. A command deadline includes retries and
cleanup; it is not a fresh allowance for every request. These limits are client
policy, not assertions about crates.io service limits.

A reader must reject a new schema version it does not understand. A format
change that alters fields or mandatory semantics increments `schema_version`;
tooling versions and schema versions remain separate. The first implementation
must publish the machine-checkable schema and fixtures beside the CLI contract.

## 5. Preparation and provenance

Preparation has no publication authority, but it does perform disposable local
writes and execute build code. It uses an isolated source reconstruction,
private Cargo output directories, the selected toolchain, and locked dependency
resolution. It records every deliberate manifest transformation, including
patch stripping, in the resolved configuration. Source checkout contents and
final packaged contents are distinct objects.

All auxiliary checks and Cargo verification finish before candidate sealing.
The preparer rediscovers the release set after preparatory execution, verifies
the selected names and versions, and hashes the final retained archives. No
later step modifies those archives. A fresh multi-crate release must verify the
packaged siblings together; inability to resolve an unpublished sibling cannot
silently become a verified release candidate. Cargo documents multi-package
packaging and packaged-dependency verification, but the chosen minimum
toolchain still needs the conformance evidence in §11.[^8]

The minimum supported Cargo toolchain is tiered by release set: 1.84.0 for a
single-crate release set and 1.90.0 for a multi-crate release set, which
stabilized multi-package publishing. Every stable release from 1.84.0 through
1.100.1 was tested for single-crate and from 1.90.0 through 1.100.1 for
multi-crate; a newer toolchain needs renewed conformance evidence. Cargo 1.84.0
always includes the lockfile; 1.83.0 omitted it for a library-only crate.
Because `cargo package --registry` is unstable before 1.90.0, single-crate
preparation confines the registry with
`--config 'registry.default="crates-io"'`; Cargo 1.89.0 does not enforce an
excluding `package.publish` list under that default, so preparation rejects it
independently, and 1.84.0's normalized manifest table order is an enumerated
normalization for the metadata gate.

The candidate graph includes the publication prerequisites Cargo requires for
the selected manifests and toolchain. Renamed, optional, build, and
target-specific dependency edges must not disappear merely because the runner
uses another platform or feature set. A versioned development dependency is an
edge; a path-only development dependency is stripped by Cargo and is not. A
non-development path dependency without a version fails before packaging. An
explicit `publish.order` must cover the release set and respect those edges; an
invalid order fails before any registry write. Current Lading only validates
the explicit list's coverage, duplicates, and names.[^9]

For a release candidate, preparation requires a clean source snapshot and
records the exact commit. The consuming workflow supplies the expected
repository and commit independently, checks that the remote release tag peels
to that commit, and applies its protected-branch or required-check policy.
Branch ancestry alone proves neither successful checks nor reviewer approval.
Tag/version agreement remains the selected caller policy for the release set.

Issue #379 landed optional provenance checks for the existing live publisher
and closed on 2026-12-05. Phase 6 may reuse that work's Git observations where
suitable, without changing its compatibility policy. Strict candidate admission
is a separate caller contract.[^10]

Version 1 reconstructs an ordinary Git root, meaning a standalone repository
whose workspace root is the repository root, self-containedly for packaging. It
refuses linked worktrees, nested workspaces, and any layout without
self-contained reconstruction before packaging, naming the limitation. Safe Git
reconstruction must preserve Cargo's file-selection context and
repository-relative paths. Copying a linked worktree's `.git` file or omitting
a parent repository's metadata is insufficient. It must never follow a copied
Git pointer back into a mutable source checkout. The existing
`stage_exclude = []` workaround only documents the standalone workspace-root
`.git` directory case.[^11]

Cargo's `.cargo_vcs_info.json` provides a consistency observation, not proof
that archive contents match the source commit. Where metadata exists, the
publisher compares its commit and validates its path syntax and confinement; it
cannot infer an independent expected package path from a source checkout it
does not hold. Preparation records the dirty-state observation. Deliberate
staging transformations may set that marker even when the original source
snapshot is clean. Admission ultimately depends on the trusted producer binding
and the admitted manifest digest.[^8]

Rehearsal candidates use `intent: rehearsal` and may have a null tag. Their
per-crate verification may be `unverified`, with the reason in the preparation
report. Publication requires `intent: release`, a non-null tag, and
`verification: verified` for every crate. A pull request rehearsing an already
released version may observe different registry bytes without authorizing an
upload. Such observations remain explicit in its report.

## 6. Registry observation and reconciliation

The registry reader queries version metadata, the relevant index entry, and the
public archive through fixed crates.io endpoints. An index entry exposes both
the archive checksum and yank state. Public archive requests carry no
credential. A Content Delivery Network (CDN) 404 alone does not establish that
the registry will accept a new publication.[^12]

A release-set name must already identify an existing crate. Survey rejects a
missing crate with a `bootstrap_required` policy failure before any upload;
`absent` below means a missing version of an existing crate. Trusted Publisher
registration remains the separate caller prerequisite in §9.1.

| State           | Required observation                                                                                  | Release action                                                |
| --------------- | ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| `absent`        | Successful registry/index observations establish no version; no contradictory archive evidence exists | Eligible for upload after admission and a fresh survey.       |
| `identical`     | Version exists, archive digest and index checksum match, and the version is not yanked                | Skip upload; retain current verification evidence.            |
| `conflict`      | A version or archive exists with a different digest                                                   | Refuse the entire release set before the first write.         |
| `yanked`        | Registry or index marks the selected version yanked                                                   | Refuse; never unyank automatically.                           |
| `indeterminate` | A required observation fails, disagrees, is malformed, or has not propagated                          | Refuse admission or stop the partial release at the deadline. |

_Table 4: Registry states and publication policy._

The reader records individual observations as well as the derived state. Yank
evidence blocks publication even when bytes match. Contradictory checksum,
existence, or yank observations remain visible and cannot produce `identical` or
`absent`. A definitive yank takes precedence, followed by a known digest
conflict; incomplete or contradictory remaining evidence yields
`indeterminate`. Transport failures, rate limiting, malformed responses, and
access denials are not absence. Bounded read retries may honour `Retry-After`
only within the remaining deadline.

`survey` returns a plan for the complete release set: `publish` when at least
one version is absent and every other version is either absent or identical,
`skip` when all versions are identical, or `refuse` otherwise. A saved survey
is diagnostic evidence, not a reservation. The publisher repeats it immediately
before its first write and rechecks each version before attempting that
version's upload. Races remain possible; crates.io has no transaction spanning
the release set.

After each accepted upload, Lading waits until the public bytes match and the
index exposes the expected non-yanked checksum before proceeding to dependent
crates. It verifies matching predecessors on a resumed run by the same rule.
Cargo's own publish command distinguishes upload acceptance from subsequent
index availability; the retained-archive path must implement that wait
explicitly.[^13]

## 7. Exact retained-archive publication

### 7.1. Metadata and transport

The pre-authentication survey validates the whole candidate and derives all
upload metadata before the shared composite requests a registry credential. The
publishing process repeats that validation before its first authenticated
write. Both read each normalized packaged root manifest and its packaged
README, never the source checkout. Dependency names, aliases, requirements,
kinds, targets, optional/default-feature flags, feature definitions, registry
fields, licence data, links, and Rust-version metadata must match Cargo's
publication payload for each supported Cargo version, compared against
submissions captured at a fixture registry (6.3.1). Differences are permitted
only when enumerated as normalization; selection of a decoy manifest as the
root manifest, unexplained differences, and unsupported metadata fail before
the first upload. The normalized manifest's table order may differ between
Cargo versions (for example `[lib]` before `[features]` on 1.84.0 and the
reverse from 1.85.0); that ordering is an enumerated normalization, not a
semantic difference. Length framing and the exact archive receipt are 6.3.2.

The transport implements Cargo's documented `PUT /api/v1/crates/new` framing: a
32-bit little-endian metadata length, metadata JSON, a 32-bit little-endian
archive length, and the retained archive bytes. It uses the raw publication
token in `Authorization`, not a Bearer prefix. It validates the response body
as well as the HTTP status; the protocol permits an `errors` body even with
status 200. Warnings remain separate from terminal failure.[^14]

The publisher takes a private validated snapshot of every input archive before
its first authenticated request, hashes it, and streams that snapshot without
reopening a caller-controlled path. It rejects changed identities or lengths.
The snapshot adds disk cost but removes accidental replacement between
validation and upload. The process already holds the token while it validates
data, but it executes no candidate code. It relies on the isolated trusted
runner described in §2; filesystem permissions do not defend against another
malicious process with the same effective authority.

Authenticated requests target only the fixed crates.io publication endpoint.
They never forward the credential across a redirect. Credential-free download
redirects, if supported, follow an explicit registry-host allowlist and bounded
redirect count. The implementation shares policy with the existing bounded
registry reader rather than building a second unbounded HTTP stack.

### 7.2. Credentials and partial failure

Lading receives a short-lived token through the fixed `CARGO_REGISTRY_TOKEN`
environment variable. It neither exchanges GitHub OIDC tokens nor discovers
Cargo credential providers in this mode. The action injects the token only into
the upload invocation, masks it, and keeps it out of reports, argv, candidate
files, and persisted caches. Read-only commands ignore credential stores and
never attach authorization headers.

The official action exchanges OIDC identity and attempts revocation in its post
step. crates.io documents a 30-minute token lifetime; its current action does
not expose an expiry output. The shared publisher sets a job timeout below that
lifetime and Lading applies the 20-minute session budget in table 3.
Expiration, an authentication failure, or an exhausted deadline stops new
uploads. A subsequent admitted attempt obtains a fresh token and resumes the
same candidate; v1 has no automatic refresh callback or long-lived-token
fallback. Hard termination may prevent revocation, so expiration remains
necessary.[^15]

An interrupted or timed-out upload has an ambiguous outcome once request bytes
may have reached the registry. Lading must not blindly retry the PUT. It
reconciles metadata, public bytes, and index state: an identical non-yanked
version completes that crate; a conflict or yank stops the run; unresolved
evidence at the deadline records a partial, indeterminate release. Retrying the
same candidate always starts with current observations.

Publication cannot roll back earlier crates. Cancellation stops new work,
closes owned resources, and attempts to flush the report. A later rerun relies
on the registry even if the previous runner died before recording success.
Automatic deletion, replacement, yanking, and continuation past an unresolved
dependency are prohibited.

## 8. CLI and reports

The proposed command group is `lading candidate`. These commands are a target
interface, not usage instructions for the current release.

| Command   | Contract                                                                                                                                                                         |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `prepare` | Discover, verify, and seal a candidate in a new output directory; default to rehearsal intent; accept explicit release intent and expected source identity.                      |
| `survey`  | Validate the candidate and upload metadata offline, inspect the entire release set, and emit `publish`, `skip`, or `refuse`; never request credentials or write to the registry. |
| `publish` | Require `--live`, independent expected identity and digest, and a fresh admissible survey; upload retained archives with bounded reconciliation.                                 |
| `verify`  | Independently validate the candidate and current registry bytes, checksums, and yank state; never rely on a previous publish report.                                             |

_Table 5: Proposed CLI responsibilities._

All commands require `--report PATH`. `prepare` accepts `--workspace-root`,
`--output`, and `--intent rehearsal|release`; release intent also requires
`--tag`, `--expected-repository`, and `--expected-commit`. Reader commands
require `--candidate`, `--expect-candidate-digest`, `--expected-repository`, and
`--expected-commit`. They also require `--expected-tag` for release intent;
rehearsal permits the recorded null tag. The caller obtains those values
through trusted workflow context and producer outputs, not by reading the
candidate and echoing its claims back. The GitHub adapter validates the run and
artefact receipt before invoking Lading; portable Lading does not call GitHub
or write `GITHUB_OUTPUT`.

Every command accepts `--deadline-seconds` as a positive integer. Preparation
defaults to 1,800 seconds and permits at most 7,200. Survey and verification
default to 600 seconds and permit at most 1,200. Publication defaults to and
permits at most 1,200 seconds. The deadline covers the complete invocation,
including validation, network operations, report writes, and cleanup; per-crate
limits never extend it. Shared wrappers choose a smaller value when the job's
remaining budget requires one.

`prepare` refuses to replace an existing output directory and seals its result
only after complete validation. It writes reports outside that directory, so
report updates cannot change candidate identity. Configuration and toolchain
selection apply only to preparation. Reader commands use the closed manifest
contract; publication accepts no workspace-root option or build hook.

Candidate reports use a distinct versioned schema from `publish` summary v1.
The report includes command, schema version, candidate digest when available,
expected and observed source identity, start/end times, overall result, and
bounded diagnostics. Each crate records these independent dimensions:

- Preparation outcome and verification reason.
- Survey state and the evidence for each registry observation.
- Expected digest, observed archive digest, and index checksum.
- Upload outcome: `not_attempted`, `skipped_identical`, `accepted`,
  `rejected`, or `unknown`.
- Public archive verification, index readiness, and observed yank state.
- Attempts, duration, and any remaining operation budget.

The writer creates and flushes an initial report before effects, updates it at
durable phase boundaries, and atomically replaces the destination. It fails
before upload if the initial report cannot be written; a later write failure
stops further uploads and makes the command fail. Neither atomic replacement
nor a success exit can guarantee a final report after a hard runner failure.
Finalization therefore requires both a successful verify job and a validated,
complete report for the exact candidate.

Exit status 0 means the selected command completed its contract. For `survey`,
that can include a successfully observed `refuse` decision; callers must check
the structured action. `prepare` with release intent, `publish`, and `verify`
return non-zero when their required verification is incomplete. Exit status 1
represents an operational or policy failure; status 2 represents invalid
invocation or input. Human diagnostics go to stderr. Human summaries remain
separate from the report; automation never parses their prose.

## 9. Shared-actions contracts

### 9.1. Shared implementation

| Proposed shared component                      | Inputs                                                                                                  | Outputs and boundary                                                                                                            |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `install-lading` composite                     | Exact supported version and verified locked distribution or immutable source revision                   | One executable path; no candidate-provided install arguments.                                                                   |
| `prepare-crates-release.yml` reusable workflow | Expected source commit, workspace path, release intent/tag, toolchain, and approved preparation profile | Candidate digest, exact artefact ID, producer run/attempt, schema version, and preparation report. No OIDC permission.          |
| `publish-crates-io` composite                  | Exact artefact receipt, expected candidate/source identity, and bounded publication policy              | Strict publication report and action result; validates and surveys, conditionally authenticates, and calls `candidate publish`. |
| `verify-crates-release.yml` reusable workflow  | Same candidate receipt and approved consumer smoke profile                                              | Complete registry verification and consumer result for that candidate. No registry credential.                                  |
| Release contract checks                        | Consumer workflow files and declared policy                                                             | Reject privilege, trigger, artefact-binding, and finalization regressions.                                                      |

_Table 6: Proposed extraction into `shared-actions`._

The new names describe intended interfaces; no existing action acquires those
contracts through this documentation change. Shared action code and transitive
actions use reviewed immutable pins. Consumer checks run only in unprivileged
jobs. The publisher does not accept arbitrary `run` strings, package URLs, or
credential refresh commands.

The consumer keeps its tag trigger, protected environment, permissions,
source/tag policy, required-check policy, smoke-test intent, and GitHub release
decision. A release workflow starts with `permissions: {}` and grants each job
only its needs. The publishing job normally needs artefact/content read access
and `id-token: write`; finalization alone receives `contents: write`.

Every release-set crate must already exist and have its own matching Trusted
Publisher registration. crates.io currently requires an API-token bootstrap for
the first publication of a new crate. That maintainer procedure is separate
from automated candidate publication; the action must not substitute a stored
token when enrolment is missing.[^15]

### 9.2. Artefact and rerun admission

The producer receipt records repository identity, source commit, workflow
identity, run ID, producing attempt, artefact ID, and candidate digest. The
adapter validates the artefact's GitHub metadata and its relationship to the
expected producer. It requires the pinned download implementation to fail on
transport digest mismatch, then verifies the candidate manifest and every
archive itself. A checksum supplied only inside the downloaded artefact is
insufficient authority.

Artefacts use unique names and immutable IDs; upload never overwrites a
candidate. A failed-job rerun receives the original successful producer's
receipt. It must not construct an artefact name from the rerun's current
`run_attempt` or choose the newest artefact with a broad name pattern. If a
producer reruns, it emits a new receipt and later admission selects that
receipt explicitly. Expired or missing artefacts fail closed; rebuilding
requires a new candidate and a new admission decision.

Release serialization uses one repository-wide group for crates.io publication,
not a group per tag. On GitHub.com the selected workflow can use
`cancel-in-progress: false` with `queue: max`; the latter retains up to 100
pending runs. The queue is bounded and does not guarantee semantic-version
ordering. Registry reconciliation remains necessary for independent publishers
and reruns.[^16]

### 9.3. Finalization

Verification runs after either successful publication or a successful
all-identical survey. A skipped publisher alone is not success: the caller must
also require successful preparation, admission, and an explicit `skip`
decision. Failed or cancelled prerequisites cannot fall through to release
creation.

The consumer smoke profile resolves the published versions from crates.io in a
fresh workspace, without local path patches or an old lockfile masking registry
resolution. It uses the consumer's declared minimum supported Rust version and
feature profile. Its result complements byte verification; neither proves the
other. Netsuke can add binary verification and asset inventory to this gate
without making binary inputs mandatory for library-only releases.

The finalizer rechecks tag/commit identity and uses exact artefact inventories.
An existing GitHub release is acceptable only if its tag and retained assets
match the admitted release; conflicting assets or an unexpected published
release fail rather than being overwritten. A GitHub failure after successful
crate publication remains a recoverable partial release: the next attempt
verifies the same registry versions before retrying finalization.

## 10. Compatibility and adoption

Existing `lading publish`, its configuration, and summary schema v1 retain
their current contracts. ADR-016 remains accepted. A candidate-aware reader may
emit an expected-digest file for the existing path, but that path still
rebuilds with Cargo and cannot claim the no-build-in-publisher invariant. It is
an explicit migration bridge, not the final publication mechanism.

Current main contains digest and summary flags absent from the published
`v0.4.0b1` CLI. Wireframe therefore pins the inspected Lading commit through a
locked tool environment. A tested release containing the required bridge and
candidate capabilities is a delivery task; the existence of a beta alone does
not satisfy it.[^17]

Adoption proceeds through the offline candidate and read-only registry slices,
then a single-crate retained publisher, then resumable dependency trains.
`shared-actions` packages the proven commands and contract checks. Wireframe
provides the first library-only integration; Netsuke follows with its binary
lane retained separately. Each consumer changes only after the shared contract
and its installed Lading version pass their acceptance gates.

Phase 5's command-runner modernization remains open. New Cargo/Git preparation
uses the existing `CommandRunner` port and the accepted adapter policy; it does
not introduce another subprocess backend. Pure candidate policy, JSON formats,
and HTTP observation can proceed independently. Roadmap dependencies identify
the particular command-boundary tasks needed for integrated preparation rather
than making every phase 6 task wait for all of phase 5. The existing
prohibition on a final Lading release while cuprum remains a prerelease still
applies.

## 11. Verification

The following properties define acceptance. They require negative evidence as
well as successful fixtures; a green upload stub alone does not establish a
safe publication boundary.

| Property                                             | Verification method and scope                                                                                                                                                                                                                  | Remaining limit                                                    |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| Candidate substitution cannot reach upload           | Property-based manifest and tar mutations cover duplicate identities, extra/missing files, unsafe paths, bad hashes, graph violations, and changed source claims; every rejection observes zero upload calls.                                  | Does not prove the admitted producer built honest source.          |
| All known conflicts precede the first write          | Generate release sets with conflict, yank, or unavailable evidence at every position; assert that the complete initial survey blocks all writes.                                                                                               | A registry change after the survey remains a race.                 |
| Retained bytes equal transmitted bytes               | A fixture registry decodes the full request body and compares the archive segment byte-for-byte with the admitted file. Golden metadata cases compare against Cargo requests captured with synthetic credentials and no crates.io publication. | Cargo version upgrades require renewed conformance evidence.       |
| Privileged execution cannot invoke candidate code    | Process-level publisher tests run without Cargo, Git, or a source checkout; sentinel build scripts, Makefiles, and provider hooks must never execute. Workflow contract checks reject such steps anywhere in the OIDC-capable job.             | Pinned tooling and runner compromise remain outside the guarantee. |
| Resumption never skips unverified state              | A generated state-machine model exercises accepted uploads with lost responses, propagation delay, auth expiry, cancellation, and report loss; progress requires matching bytes, checksum, and non-yanked state.                               | A finite model cannot prove external service availability.         |
| Required reports never turn uncertainty into success | Inject initial and post-upload filesystem failures, truncated JSON, missing reports, and mismatched candidate IDs; assert failed admission or finalization and explicit partial outcomes.                                                      | Hard termination can prevent any final report.                     |

_Table 7: Falsifiable properties and their verification boundaries._

End-to-end coverage must combine release/rehearsal intent,
fresh/partial/existing versions, valid/invalid explicit order,
virtual/nested/worktree layouts, same/different per-crate versions,
renamed/optional/target dependencies, expired artefacts, original-producer
reruns, and successful/skipped/failed publisher jobs. Pairwise coverage is
useful for ordinary combinations; the high-risk sequences in table 7 need
explicit cases regardless of pairwise selection.

The consumer acceptance lane uses a fixture registry for write behaviour and
real packaged crates for Cargo metadata and dependency checks. Ordinary tests
must never publish to crates.io. A maintainer-authorized real release can later
validate enrolment, OIDC exchange, propagation, and public consumer behaviour;
its run and candidate identity must be retained as operational evidence rather
than inferred from simulated tests.

## 12. Decisions and ratification gates

[ADR-017](adrs/adr-0017-publish-retained-release-candidates.md) accepted on
2026-12-22 retained archives as the publication input, a portable Lading core,
and caller-owned GitHub authority. It leaves ADR-016's existing command intact.

The main rejected alternatives are rebuilding with `cargo publish`, moving all
registry policy into action scripts, and treating post-upload comparison as
permission to finalize. Rebuilding retains arbitrary execution beside the
credential; script-only policy duplicates semantics across repositories;
post-upload comparison detects a bad irreversible effect after it occurred.
Direct retained upload instead assumes responsibility for Cargo metadata
compatibility, which the conformance gate must justify.

The 6.1.1 ratification (2026-12-22; Cargo floor amended 2026-12-26) settled:

- The candidate/report schemas, exit semantics, resource limits, and minimum
  supported Cargo toolchain: Cargo 1.84.0 minimum for a single-crate release
  set and Cargo 1.90.0 minimum for a multi-crate release set, tested through
  1.100.1 (see
  [ADR-017 amendments](adrs/adr-0017-publish-retained-release-candidates.md#amendments)).
- The complete dependency-edge rules and upload-metadata compatibility
  envelope, with failure before publication for unsupported cases.
- The first supported Git layouts (ordinary self-contained roots) and the
  explicit refusal policy for layouts without faithful reconstruction.
- The producer-receipt contract and the caller's tag/version and required-check
  policies; these cannot be inferred from candidate assertions.
- The responsibility split: exact released pins, enrolment, and controlled
  release acceptance belong to the 6.5–6.6 owners, with the owner's agreement
  to that timing recorded in the 6.1.1 ExecPlan.

Alternative registries, automatic first-crate bootstrap, cross-repository
release transactions, signing and attestations, and binary release
generalization remain deferred. Phase 6's completion criterion is the specified
crates.io path, demonstrated by retained candidates, resumable multi-crate
publication, independent evidence, and the planned Wireframe and Netsuke
crate-lane migrations.

## References

Repository observations use the inspected revisions below. External protocol
and platform documentation was checked on 2026-12-02.

[^1]: Lading
      [ADR-016](adrs/adr-0016-verify-archives-against-expected-digests.md)
    and [publication pipeline](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/lading/commands/publish_pipeline.py).

[^2]: Lading
      [outcome schema](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/lading/commands/publish_outcome_report.py)
    and [best-effort finalizer](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/lading/commands/publish_outcome_finalizer.py).

[^3]: Wireframe
      [release workflow](https://github.com/leynos/wireframe/blob/5b663dba96bd56bdcdb19b7f997786688fc9dac5/.github/workflows/release.yml)
    and [preparation workflow](https://github.com/leynos/wireframe/blob/5b663dba96bd56bdcdb19b7f997786688fc9dac5/.github/workflows/release-package.yml).

[^4]: Netsuke
      [retained archive publisher](https://github.com/leynos/netsuke/blob/689d364bf49ce9d3dca1d7793a9adc5c6290c6b7/.github/actions/publish-crates-io/action.yml)
    and [release workflow](https://github.com/leynos/netsuke/blob/689d364bf49ce9d3dca1d7793a9adc5c6290c6b7/.github/workflows/release.yml).

[^5]: GitHub
      [OpenID Connect reference](https://docs.github.com/en/actions/reference/security/oidc).
    The whole-job privilege conclusion follows from the documented
    `id-token: write` scope and token-request interface.

[^6]: GitHub
      [OIDC with reusable workflows](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-with-reusable-workflows);
    crates.io [GitHub claims](https://github.com/rust-lang/crates.io/blob/f348ad4f1de25c06dd935f125b391e849bb49fd9/crates/crates_io_trustpub/src/github/claims.rs)
    and [token exchange](https://github.com/rust-lang/crates.io/blob/f348ad4f1de25c06dd935f125b391e849bb49fd9/src/controllers/trustpub/tokens/exchange/mod.rs).

[^7]: Netsuke
      [upload metadata extraction](https://github.com/leynos/netsuke/blob/689d364bf49ce9d3dca1d7793a9adc5c6290c6b7/scripts/crates_io_upload_metadata.py).

[^8]: Cargo
      [`cargo package`](https://doc.rust-lang.org/cargo/commands/cargo-package.html),
    including packaged dependency verification and `.cargo_vcs_info.json`.

[^9]: Lading
      [configured publication order](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/lading/commands/publish_plan.py).

[^10]: Lading [issue #379](https://github.com/leynos/lading/issues/379), closed
    on 2026-12-05 by the optional provenance checks now in the live publisher.

[^11]: Lading
       [users' guide](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/docs/users-guide.md),
    staging and expected-digest sections.

[^12]: Cargo
       [registry index format](https://doc.rust-lang.org/cargo/reference/registry-index.html)
    and Lading's current [bounded archive reader](https://github.com/leynos/lading/blob/a6877a59f9d59afe0560cee92437edc29ac08c55/lading/commands/publish_registry.py).

[^13]: Cargo
       [`cargo publish`](https://doc.rust-lang.org/cargo/commands/cargo-publish.html).

[^14]: Cargo
       [registry Web API](https://doc.rust-lang.org/cargo/reference/registry-web-api.html).

[^15]: crates.io
       [Trusted Publishing documentation](https://github.com/rust-lang/crates.io/blob/f348ad4f1de25c06dd935f125b391e849bb49fd9/svelte/src/routes/docs/trusted-publishing/%2Bpage.svelte);
    official authentication action [exchange](https://github.com/rust-lang/crates-io-auth-action/blob/3268eb413133e2960fa4ae0e963ca76380c54cd9/src/main.ts)
    and [revocation](https://github.com/rust-lang/crates-io-auth-action/blob/3268eb413133e2960fa4ae0e963ca76380c54cd9/src/post.ts).

[^16]: GitHub
       [workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

[^17]: Lading
       [`v0.4.0b1` CLI options](https://github.com/leynos/lading/blob/v0.4.0b1/lading/cli_options.py)
    and Wireframe's [locked Lading source pin](https://github.com/leynos/wireframe/blob/5b663dba96bd56bdcdb19b7f997786688fc9dac5/tools/lading/pyproject.toml).
