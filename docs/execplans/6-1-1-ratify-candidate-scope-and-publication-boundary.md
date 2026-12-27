# Ratify the candidate scope and publication boundary (6.1.1)

Status: COMPLETE

Implementation and gates are finished; the pull request is pending merge. Plan
approved by the repository owner on 2026-12-22. Approval permitted
documentation work only and did not authorize a release. ADR-017 was accepted
by the owner on 2026-12-26 with the tiered Cargo floor (1.84.0 single-crate,
1.90.0 multi-crate).

## Purpose and outcome

A maintainer should be able to decide which crates.io candidates a caller may
admit, which job can hold publication authority, and which evidence permits
finalization. Deliver one accepted decision and a consistent design. Leave
[roadmap 6.1.1](../roadmap.md#61-prepare-a-portable-candidate-with-explicit-provenance)
open until the decision and its evidence are complete.

## Conformance basis

The baseline is Lading `63703cef1bedc4bc7b511419e6044025222f2626` on `main`.
Start with [contents](../contents.md), [layout](../repository-layout.md) and the
[ADR rules](../documentation-style-guide.md#architectural-decision-records-adrs).
Read [ADR-017](../adrs/adr-0017-publish-retained-release-candidates.md)
alongside the [candidate design](../release-candidates-design.md). Sections 2
and 12 define the decision, §§3–9 supply the proposed contracts and §§10–11
separate adoption from verification. Preserve
[ADR-016](../adrs/adr-0016-verify-archives-against-expected-digests.md).

Use `execplans` for updates and only `codegraph-mcp` for exploration. Use
`hexagonal-architecture` for ownership and `python-router`, `kani` and `verus`
for verification selection. All five requested technical skills were available.
Use `firecrawl-mcp` for upstream gaps. Cargo's package reference[^1] and
registry API[^2] describe the interfaces. Neither establishes a tested minimum
version.

## Context and orientation

The [Lading design](../lading-design.md) and [users' guide](../users-guide.md)
describe today's publisher. Its `publish --expect-digests` bridge still lets
Cargo repackage. Preserve its configuration, opt-in provenance and summary v1.
Issue 379[^3] closed on 2026-12-05. The design §5 and roadmap 6.1.3 still
describe active work. Reuse suitable Git observations later. They cannot
establish candidate admission by themselves.

Roadmap 5.2.1 and 5.2.2 are checked. The latter satisfies the command
prerequisite for 6.1.3. Leave both closed. Pure policy and HTTP work need no
blanket phase 5 dependency. Consult the
[developers' guide](../developers-guide.md) for runner conventions and the
[CmdMox guide](../cmd-mox-usage-guide.md) for command isolation. Read the
[Cuprum guide](../cuprum-users-guide.md) alongside the
[adoption assessment](../cuprum-v0-2-0-beta1-adoption-assessment.md). No runner
or library change follows here.

The decision feeds offline loading (6.1.2) and reconstruction (6.1.3). Ordering
(6.1.4) needs the reader. Preparation (6.1.5) needs all three. Keep 6.2
observation, 6.3 publication, 6.4 resumption, 6.5 release and 6.6 adoption
separate. The [phase 6 plan](docs-candidates-trusted-publishing-phase-6.md)
completed the proposal only. Its file scope included navigation and a test fix.
No repeated budget increases were identified. The existing proposal and design
leave only decision text, reconciliation and roadmap closure.

## Constraints

Change only this plan during planning. After approval, keep all work in the
three documents identified below and this living plan. Exclude runtime code,
schemas as files, fixtures as files, tests, new abstractions, packaging,
credentials, workflow changes and live operations. No user behaviour, internal
API or developer convention changes. Reopen scope before any change requiring
guide updates. Leave completed plans untouched.

Exclude alternative registries as release targets, first-crate bootstrap,
automatic yanking or unyanking, version bumps, signing, attestations, binaries,
release notes and cross-repository transactions. A local fixture registry is
only a future test oracle. Lading cannot close work in shared-actions,
Wireframe or Netsuke.

## Verification plan

Model a candidate as retained `candidate.json` bytes and a non-empty ordered
map from unique crate names to versions and SHA-256 digests. The receipt binds
the manifest digest to an expected producer. Model each registry observation
separately from each write outcome and each consumer result. Review the
following implications before editing the decision.

- **Identity.** Check the independent digest against the exact manifest bytes,
  require a unique closed interpretation and match every inventory entry to one
  validated private snapshot of measured length. Sending it without reopening a
  path preserves the checked bytes. This relies on trusted tooling, isolation
  and digest integrity. It says nothing about honest production.
- **Admission.** Require the producer binding, verified release intent, tag,
  expected source, valid graph, supported metadata and a fresh whole-set
  survey. Taking the conjunction over every member makes one late conflict
  sufficient to block the first write. Unavailable evidence cannot prove
  absence. An identical version still needs verification.
- **Completion.** A write response supplies no observation of public bytes.
  Require a fresh credential-free verifier, matching download digest and index
  checksum, non-yanked version and complete same-candidate report with
  successful verification exit. Consumer installation and smoke results require
  separate witnesses. After uncertain writes, resurvey the admitted candidate.
  A local checkpoint cannot establish remote state.

These are decision review arguments under §2's trusted runner, workflow and
pinned tooling assumptions. Observations can become stale. No executable
predicate or new axiom is introduced. Manual counterexamples below test the
wording only. No Rust extension, Python interoperability layer, solver, bounded
model, property suite or new dependency is justified. No proof or model command
applies. There is no changed executable surface for new pytest, pytest-bdd,
syrupy, Hypothesis, CrossHair, Rust, CmdMox or end-to-end tests. Later adapter
work needs isolated command tests and real consumer witnesses. Existing source
tests cannot qualify an installed beta, establish registry provenance or show
that a downstream consumer works.

## Plan of work

### M1. Prepare the owner decision

After plan approval, run the following from the repository root. Read the
indexed documents again at the recorded base. If the task is already checked or
superseded, stop and report the evidence. Save the initial state for M2.

```bash
git branch --show-current
git status --short
git rev-parse HEAD
git diff --stat origin/main...HEAD
```

Expect the branch named by this plan's filename without `.md`, a clean tree and
only the plan relative to the original base. Resolve drift before work. The
initial negative witness is a Proposed ADR with outstanding decisions and no
qualified Cargo floor. Record the following five rows in this plan for owner
review, each with a proposed value, source, blocker and affected task. Keep
ADR-017 Proposed until the owner accepts the complete decision.

1. **Formats and limits (§§2, 4, 8).** Propose crates.io v1 for single and
   virtual or ordinary multi-crate workspaces. Record per-crate versions.
   Callers select tag mapping and any lockstep rule. Reject unknown versions,
   fields, duplicate keys and unsafe or extra files. Increment `schema_version`
   for field or mandatory semantic changes independently of tool releases.
   Ratify the exact candidate and separate operation report fields, §4.2 limits
   and §8 deadlines including cleanup. Require durable reports outside the
   candidate. Confirm exit 0 for completed commands including survey refusal, 1
   for policy or operational failure and 2 for invalid input.
2. **Cargo and graph (§5).** Require an exact minimum and explicit supported
   versions with the witness below. Set the dependency rules for renamed,
   optional, target-specific, build and development dependencies against that
   Cargo evidence. Require complete, acyclic, compatible sibling order even for
   explicit lists. Block unresolved cases before packaging or publication.
3. **Metadata (§§7, 11).** Agree the comparison rule now. In 6.3.1 compare
   metadata derived from the exact packaged root manifest and README against
   independent Cargo submissions captured at a fixture registry for each
   supported version. Compare dependency names, aliases, requirements, flags,
   kinds, targets, registries, features, licence, links and Rust version.
   Enumerate permitted normalization and reject unexplained differences, decoy
   manifest selection and unsupported fields before authentication. Repeat
   validation before writes. A 6.2.4 survey alone cannot qualify this gate.
   Leave length framing and exact archive receipt to 6.3.2.
4. **Source and authority (§§3, 5, 9).** Decide the supported Git layouts.
   Require self-contained reconstruction for ordinary roots and explicit
   refusal before packaging for linked or nested layouts until demonstrated
   safe. Require clean release source and a remote tag peeling to the expected
   commit. Lading owns portable validation, ordering, observation, upload and
   recovery. Shared actions own pinned installation, transport, receipt
   validation, OpenID Connect (OIDC) exchange and output translation. Bind
   repository, commit, workflow, run, producer attempt, immutable artefact ID
   and digest independently. Reuse the successful receipt on failed-job reruns.
   Rerunning production requires new admission.
5. **Caller policy (§§9–12).** Callers own triggers, checks, tag rules,
   protected environments, permissions, serialization, smoke tests and
   finalization. Keep the pinned composite in the caller's publisher job.
   Exclude candidate code, Cargo, build hooks and arbitrary providers from that
   entire OIDC-capable job, even before exchange. Prepare and verify separately
   without publication authority. Agree the pin selection, enrolment and
   controlled release procedure. Explicitly assign actual released pins,
   protected settings and live evidence to 6.5–6.6 owners. Obtain owner
   agreement to this timing or leave §12 open.

### Owner dispositions (proposed 2026-12-22; accepted 2026-12-26)

The repository owner issued the implementation directive in Lody session
`f91e2333-11b2-420e-a06c-2c08b2ee1c45` on 2026-12-22 at 20:28 UTC:

> Begin implementation. use /sdlc-implementation … plan:
> 6-1-1-ratify-candidate-scope-and-publication-boundary … Mark the plan
> (docs/execplans/6-1-1-ratify-candidate-scope-and-publication-boundary.md) as
> approved prior to beginning. … Do not end your turn until implementation is
> complete, taken the PR through the babysitting process to equilibrium and
> merged.

That directive approved the plan and directed both implementation milestones to
completion and merge; it did not by itself accept an architectural decision.
The five rows below record the values proposed on 2026-12-22. On 2026-12-26 the
owner explicitly accepted ADR-017 with those five 6.1.1 decisions **as
amended** by the tiered Cargo floor: "Accept with changes" (00:49 UTC) followed
by "Cargo baseline tiered floor — 1.84 for single crate publication, 1.90 for
workspace publication" (00:55 UTC). See "Owner acceptance and amendment" below.
ADR-017 stayed Proposed until that explicit acceptance.

1. **Formats and limits (§§2, 4, 8).**
   - Proposed value: ratify candidate schema v1 for crates.io single-crate and
     ordinary or virtual multi-crate workspaces, with per-crate versions and
     caller-selected tag mapping and lockstep rules. Readers reject unknown
     schema versions, fields, duplicate keys, and unsafe, extra, missing, or
     non-regular files. `schema_version` increments for field or mandatory
     semantic changes independently of tool releases. The candidate manifest,
     retained archive, metadata, registry-observation, publication-session,
     and command-deadline limits in design §4.2 and §8 are ratified as
     written; cleanup is included in a command deadline and reports are
     durable and live outside the candidate. Exit status 0 means the selected
     command completed its contract, including survey refusal; 1 is a policy
     or operational failure; 2 is invalid invocation or input.
   - Source: design §§2, 4, and 8; Cargo registry Web API.
   - Blocker: none.
   - Affected tasks: 6.1.2, 6.1.5, 6.2.3, 6.2.4, 6.3.4, 6.4.3.
   - Owner disposition: accepted as proposed on 2026-12-26.
2. **Cargo and graph (§5).**
   - Proposed value: require exact minimum Cargo 1.90.0 (Rust 1.90.0); record
     the tested supported range 1.90.0 through 1.100.1 and require renewed
     conformance evidence for a newer toolchain. Renamed, optional, build, and
     target-specific dependencies are publication edges regardless of the
     runner's platform or feature selection. A versioned development
     dependency is an edge; a path-only development dependency is stripped by
     Cargo and is not. A non-development path dependency without a version
     fails before packaging. Require a complete, acyclic sibling order
     satisfying those edges, including for explicit lists; unresolved cases
     block packaging and publication.
   - Source: design §5; Cargo 1.90.0 changelog; the baseline witness below.
   - Blocker: none.
   - Amended value (2026-12-26): tiered Cargo floor — exact minimum Cargo 1.84.0
     (Rust 1.84.0) for a single-crate release set and Cargo 1.90.0 (Rust 1.90.0)
     for a multi-crate release set; 1.84.0 through 1.100.1 tested for
     single-crate and 1.90.0 through 1.100.1 for multi-crate, with renewed
     conformance evidence for newer toolchains. Single-crate preparation
     confines the registry with `--config 'registry.default="crates-io"'`
     (`cargo package --registry` is unstable before 1.90.0) and independently
     rejects a `package.publish` list excluding crates-io (Cargo 1.89.0 does
     not enforce it); 1.84.0's normalized manifest table order is an enumerated
     normalization for the metadata gate. The dependency-edge and sibling-order
     rules below are unchanged.
   - Affected tasks: 6.1.4, 6.1.5, 6.3.1, 6.3.2.
   - Owner disposition: proposed 2026-12-22; accepted with the tiered Cargo
     floor amendment on 2026-12-26 (see "Owner acceptance and amendment").
3. **Metadata (§§7, 11).**
   - Proposed value: in 6.3.1 compare metadata derived from the exact packaged
     root manifest and packaged README against independent Cargo submissions
     captured at a fixture registry for each supported Cargo version. Compare
     dependency names, aliases, requirements, flags, kinds, targets,
     registries, features, licence data, links, and Rust version. Enumerate
     permitted normalization and reject unexplained differences, decoy manifest
     selection, and unsupported fields before authentication. Repeat
     validation before writes. A 6.2.4 survey alone cannot qualify this gate.
     Leave length framing and the exact archive receipt to 6.3.2.
   - Source: design §§7 and 11; Cargo registry Web API; Cargo package
     reference.
   - Blocker: none.
   - Affected tasks: 6.2.4, 6.3.1, 6.3.2, 6.3.4.
   - Owner disposition: accepted as proposed on 2026-12-26.
4. **Source and authority (§§3, 5, 9).**
   - Proposed value: version 1 supports an ordinary Git root, meaning a
     standalone repository whose workspace root is the repository root,
     reconstructed self-containedly for packaging. Linked worktrees, nested
     workspaces, and any layout without self-contained reconstruction are
     refused before packaging until demonstrated safe. Require a clean release
     source and a remote release tag peeling to the expected commit. Lading
     owns portable validation, ordering, registry observation, upload, and
     recovery. `shared-actions` owns pinned installation, transport, receipt
     validation, OpenID Connect (OIDC) exchange, and output translation.
     Independently bind repository, commit, workflow, run, producer attempt,
     immutable artefact ID, and candidate digest. Reuse the successful receipt
     on failed-job reruns; rerunning production requires new admission.
   - Source: design §§3, 5, and 9; ADR-017.
   - Blocker: none.
   - Affected tasks: 6.1.3, 6.2, 6.3, 6.4, 6.5, 6.6.
   - Owner disposition: accepted as proposed on 2026-12-26.
5. **Caller policy (§§9–12).**
   - Proposed value: callers own triggers, checks, tag rules, protected
     environments, permissions, serialization, smoke tests, and finalization.
     Keep the pinned composite in the caller's publisher job. Exclude
     candidate code, Cargo, build hooks, and arbitrary credential providers
     from that entire OIDC-capable job, even before exchange. Prepare and
     verify separately without publication authority. Select exact released
     Lading and reviewed immutable shared-action pins, require Trusted
     Publisher enrolment for every release-set crate, and use a controlled
     release procedure. Assign actual released pins, protected settings, and
     live evidence to the 6.5–6.6 owners; the owner accepts this timing.
   - Source: design §§9–12; ADR-017.
   - Blocker: none; owner agreement to the 6.5–6.6 assignment is recorded
     here.
   - Affected tasks: 6.5, 6.6.
   - Owner disposition: accepted as proposed on 2026-12-26.

### Owner acceptance and amendment (2026-12-26)

On 2026-12-26 the repository owner explicitly answered the M2 acceptance
question in Lody session `f91e2333-11b2-420e-a06c-2c08b2ee1c45`. At 00:49 UTC
the owner answered "Accept with changes" to acceptance of ADR-017 with the five
recorded 6.1.1 decisions; at 00:55 UTC the owner named the change:

> Cargo baseline tiered floor — 1.84 for single crate publication, 1.90 for
> workspace publication.

The owner therefore accepted ADR-017 with the five recorded 6.1.1 decisions
**as amended** on 2026-12-26: the "Cargo floor and graph" decision (row 2) is
replaced by a tiered floor — Cargo 1.84.0 minimum for a single-crate release
set and Cargo 1.90.0 minimum for a multi-crate (workspace) release set, with
1.84.0 through 1.100.1 tested for single-crate and 1.90.0 through 1.100.1 for
multi-crate. Rows 1, 3, 4 and 5 were proposed on 2026-12-22 and accepted as
proposed on 2026-12-26. The amendment is recorded in ADR-017 under
[Amendments](../adrs/adr-0017-publish-retained-release-candidates.md#amendments)
and reconciled in design §§5, 7.1 and 12. This owner acceptance also records
the exception that M2 had already been implemented before the acceptance was
given: the owner was shown that state and accepted the record as amended.

### Operator evidence for M1

The owner alone selects the support commitment and supplies or accepts a
reproducible Cargo transcript. An existing equivalent witness suffices.
Otherwise, on an isolated credential-free host use an installed exact Rust
toolchain selected by the owner (`TOOLCHAIN`). In a disposable, clean virtual
workspace use two unpublished, uniquely named library members at 0.1.0 and
0.2.0. The latter depends on the former by path and exact version `=0.1.0` and
calls its public function. Include a current lockfile. Record fixture revision,
manifest and lockfile hashes, tool versions, logs and exit codes.

```bash
rustup run "$TOOLCHAIN" cargo --version --verbose
rustup run "$TOOLCHAIN" cargo package --locked --workspace -vv
```

Require exit 0 and verification of both packaged siblings with no published
copy available. Repeat in a fresh copy with the sibling requirement changed to
`=0.1.1`. Require non-zero for the mismatch. A stale lockfile alone, network
error or missing toolchain proves nothing. Repeat for each proposed version.
Never weaken verification. No operator run occurs during planning.

M1 passes when the five rows have explicit owner dispositions, the baseline has
evidence and the review cases below agree. Run the common gates. Retain the
decision and evidence links in the plan. If incomplete, remain Proposed and
record the exact open prerequisite. No production state needs recovery.

### Recorded baseline evidence (2026-12-22)

Fixture and logs are retained outside the product diff under the repository
scratch sidecar `github---leynos---lading.scratch/experiments/cargo-witness/`.
The fixture is not a Git repository; its revision is the file hashes below. The
two unpublished library members are `lading-witness-alpha` 0.1.0 and
`lading-witness-beta` 0.2.0, the latter depending on the former by path and
exact version. The fixture manifests and `Cargo.lock` hash:

```plaintext
82f3bebd82dd0383344f3eed0a46a439dcdc3db2b3f67da4418933b277beed07  Cargo.toml
88550bf8e1ea2608e3db9fd089166d5ab3931b2cd4b00bc96d070c15d0f4bd9a  Cargo.lock
b7dd711a543a984cf7857e3077f1c489e92e904d38ef9fc2f1e55d04b26c1a7d  a/Cargo.toml
4b29370537b72b0ffbbf549763625cb454764c8665e0edf0937d28390d425cf1  a/src/lib.rs
dc17ba240425e2864841c69600d5f1ecbc7a672b66351066c88089bf8d7730f1  b/Cargo.toml
d1d3067a08f7007123078b4b1bc11b91f885acacf37b1db997d2aa6c5887a9b5  b/src/lib.rs
44fa9df83be1c916aca7c90fec0c86a073995d98d8d744075218ebc89f4c0422  mismatch/b/Cargo.toml
```

The selected toolchain was `1.90.0` (`cargo 1.90.0`, commit `840b83a10`,
2025-07-30; `rustc 1.90.0`, commit `1159e78c4`, 2025-09-14). With no published
copy of either crate available:

- `rustup run 1.90.0 cargo package --locked --workspace -vv` exited 0 and
  verified both siblings; Cargo logged
  `Unpacking lading-witness-alpha v0.1.0 (registry .../tmp-registry)`.
- Changing beta's sibling requirement to `=0.1.1` in a fresh copy exited 101
  with `failed to select a version for the requirement ... = "=0.1.1"`.
- A stale-`Cargo.lock` control with unchanged requirements exited 101 with the
  lockfile-needs-updating error, so the mismatch result is the requirement, not
  the lockfile.
- The same base and mismatch witness repeated across every stable Rust release
  from 1.90.0 through 1.100.1: Cargo 1.90.0, 1.91.0, 1.91.1, 1.92.0, 1.93.0,
  1.93.1, 1.94.0, 1.94.1, 1.95.0, 1.96.0, 1.96.1, 1.97.0, 1.97.1, 1.98.0,
  1.98.1, 1.99.0, 1.99.1, 1.100.0, and 1.100.1 (19 toolchains) gave base exit 0
  and mismatch exit 101 on every version. Every published Rust release in that
  interval was tested; the range therefore contains no untested gap.
- Cargo 1.85.0, 1.88.0, and 1.89.0 failed the base case with
  `no matching package named lading-witness-alpha found`, searching the
  crates.io index, so the multi-crate floor is 1.90.0. The Cargo 1.90.0
  changelog records "Stabilize multi-package publishing" (`#15636`, `#15711`).

Dependency-edge probes on Cargo 1.90.0 with `members = ["aaa", "zzz"]` and a
dependency whose name sorts after its dependent showed Cargo ordering the
dependent predecessor first (`Uploading lading-witness-zeta`, then
`lading-witness-abeta`) for a normal, renamed, optional, build,
target-specific, and versioned development dependency. A path-only development
dependency had no publication edge, which matches the `cargo package` reference
that only dev-dependencies may omit the version; a path-only normal, build, or
target-specific dependency failed `cargo package` with
`all dependencies must have a version requirement specified when packaging`.

### Single-crate tier evidence (2026-12-26)

The owner amended the Cargo floor on 2026-12-26 to a tiered minimum: 1.84.0 for
single-crate release sets and 1.90.0 for multi-crate release sets. The
single-crate witness and logs are retained under
`github---leynos---lading.scratch/experiments/cargo-witness-single/`. Its
standalone fixture is `lading-witness-solo` 0.1.0 (a library with a lockfile
v4), hashing:

```plaintext
c98791df8a3901c0734493b4c3a8b5bb08d745e571b08cafb3b9ae28430c8a1d  Cargo.toml
fa52d4fced21f7f9a6b08015a44c0c419de6bc4c263ec97d5861b1ec6be09dd7  Cargo.lock
aa416f0d9e024379b2debe3d4b11bd5b6c9ab87b315d87bc16258d62591a8a7b  src/lib.rs
```

The `package.publish` probe hashes:

```plaintext
7bae7c3e642f18dc32616ce4107c90ac5e4ed7018f0da3db2db30a0445bcd0a5  publist/Cargo.toml
c03458fe137a6dd14e07e07319a7c56fb38a374b36ca5d27fae5d8ec32549020  publist/Cargo.lock
4c81694442534ca400774acc5604f7ccae04190a378981984d414488ed60114e  publist/src/lib.rs
```

The two-member unpublished sibling fixture (`lading-witness-app` depending by
path and `=0.1.0` on `lading-witness-dep`) hashes:

```plaintext
379981794b8050c386d9df69d4c71a2c180d99bda5c37d0ddb9e3d4f94603627  Cargo.toml
dac60e8fe2cddd6f79783cccbb86ade565d2d48238a0007ebf954099a50533f2  Cargo.lock
bfa4a5c34298534a38f9260e24c88dd7930771c07baccbff8ec846d109151619  app/Cargo.toml
1b8757c5ce9a79cbddc1d7d8d51c9d592c2bb5e672b2a3dcc479d963f12a844a  app/src/lib.rs
c7ece9d342970a2742894a089a5a6ec61d6b667c1e4357ec512997bba76f95e7  dep/Cargo.toml
1daac310d240529836dcbe477da8542ab18290f81c67aa50e8d1676133f56d20  dep/src/lib.rs
```

Every stable Rust release from 1.84.0 through 1.100.1 (27 toolchains) was
tested. The columns are: (a) single-crate
`cargo package --locked --config 'registry.default="crates-io"'`; (b) the same
with a hostile ambient `CARGO_REGISTRY_DEFAULT=no-such-registry`; (c) `publist`
with `publish = ["other-registry"]` under the same `--config`; (d) single-crate
`cargo package --locked --registry crates-io`; (e) the two-member sibling
fixture `cargo package --locked --workspace`.

| Cargo               | (a) cfg | (b) hostile env | (c) publish-exclude | (d) --registry | (e) siblings |
| ------------------- | ------- | --------------- | ------------------- | -------------- | ------------ |
| 1.84.0              | 0       | 0               | 101                 | 101            | 101          |
| 1.84.1              | 0       | 0               | 101                 | 101            | 101          |
| 1.85.0              | 0       | 0               | 101                 | 101            | 101          |
| 1.85.1              | 0       | 0               | 101                 | 101            | 101          |
| 1.86.0              | 0       | 0               | 101                 | 101            | 101          |
| 1.87.0              | 0       | 0               | 101                 | 101            | 101          |
| 1.88.0              | 0       | 0               | 101                 | 101            | 101          |
| 1.89.0              | 0       | 0               | **0**               | 101            | 101          |
| 1.90.0–1.100.1 (19) | 0       | 0               | 101                 | 0              | 0            |

The 1.84.1 and 1.85.1 runs used the same fixtures and commands; their logs are
retained under
`github---leynos---lading.scratch/experiments/cargo-witness-single/patch-1.84.1-1.85.1/`.

Notable evidence:

- `cargo package --registry crates-io` failed on 1.84.0–1.89.0 saying the
  `--registry` flag is unstable and only available on the nightly channel
  (Cargo issue #13947). The `--config 'registry.default="crates-io"'` form
  confined the registry on every version, including against a hostile
  `CARGO_REGISTRY_DEFAULT` and a configuration-file `registry.default` (1.84.0
  through 1.100.1).
- Cargo 1.89.0 exited 0 for `publish = ["other-registry"]` and `["alt"]` under
  that confinement, while 1.84.0–1.88.0 and 1.90.0–1.100.1 exited 101 with
  ``error: `...` cannot be packaged. The registry `crates-io` is not listed in
  the `package.publish` value in Cargo.toml``.
  Lading must therefore check `package.publish` independently on every
  supported version.
- Cargo 1.83.0 packaged the standalone library without `Cargo.lock`; 1.84.0 and
  every later tested version always included `Cargo.lock` (Cargo 1.84 changelog
  `#14815`).
- Cargo 1.84.0 and 1.84.1 normalize a `Cargo.toml` with both a `[lib]` table
  and `[features]` with `[lib]` before `[features]`; 1.85.0 onwards puts
  `[features]` before `[lib]` (1.85.1 confirmed). The metadata gate must treat
  that section order as an enumerated normalization.
- `cargo publish --registry` (dry run) is stable on 1.84.0 onwards, and the
  single-member virtual workspace packaged on 1.84.0, 1.90.0 and 1.100.1.

### M2. Record and close the decision

Only after the owner explicitly says “Accept ADR-017 with the recorded 6.1.1
decisions”, update its Status with acceptance date and summary, Date, decision,
consequences and remaining downstream gates. Reconcile design §§2–12 with the
same values and link the accepted ADR. Correct stale #379 references in §5 and
6.1.3 without changing that task's scope. Keep candidate commands prospective.
Preserve ADR-016 and the old report contract.

Apply the cases below again and run the common gates. Only after passing, mark
6.1.1 alone complete and repeat the gates on the final tree. Retain the owner
decision, reviewed revision, case outcomes, logs and unresolved downstream
prerequisites. Commit the coherent documentation change together.

## Acceptance cases

Use these manual scenarios in this plan at M1 and M2. Record the controlling
section and result for each. Any ambiguous answer fails review.

```gherkin
Feature: Decide whether a retained release may proceed
  Scenario: Distinct sibling versions
    Given a verified release set with compatible siblings and a valid receipt
    When caller tag policy permits both versions and the full survey permits upload
    Then only the admitted archives are eligible for publication

  Scenario: A successful survey refuses
    Given a conflict on the last sibling or an unavailable index
    When survey exits zero with action refuse
    Then no sibling may be uploaded

  Scenario: Substitution
    Given a changed producer attempt or a changed archive under the same name
    When admission checks the independent receipt and inventory
    Then publication is blocked

  Scenario: Evidence lost after upload
    Given an accepted upload with a missing final report
    When the caller considers finalization
    Then it must stop and reconcile the same candidate independently
```

Repeat the first case with rehearsal intent, an unknown schema, one archive
over the limit and a renamed dependency omitted from metadata, independently.
Each must block publication. Substitute a yanked version or mismatched index
checksum after upload. Each blocks completion even with a passing smoke test.

### Manual acceptance-case outcomes at M1 (2026-12-22)

Reviewed while ADR-017 was still Proposed and the design was at the recorded
baseline `63703cef`, before M2 reconciliation. Each row names the controlling
section in that baseline design; the section numbers did not change.

- **Distinct sibling versions — passes.** Design §2.1 (per-crate versions;
  caller tag policy) and §4.1 (`crates` order, `publish_after`) admit siblings
  at different versions; only the admitted archives are named by the manifest
  digest.
- **A successful survey refuses — passes.** Design §6 (`refuse` plan) and §8
  (exit 0 with a structured `refuse` action) block every sibling upload after
  one late conflict or an unavailable index.
- **Substitution — passes.** Design §2.2 invariant 1 and §7.1 (independent
  receipt, private validated snapshot, per-archive digest) block publication on
  a changed producer attempt or a changed archive under the same name.
- **Evidence lost after upload — passes.** Design §2.2 invariant 7 and §8
  (durable reports; finalization requires a successful verify job and a
  complete report) stop finalization and require independent reconciliation.
- **Rehearsal intent — blocks publication.** Design §5 (publication requires
  `intent: release`, a non-null tag, and `verification: verified` for every
  crate).
- **Unknown schema — blocks publication.** Design §4.2 (readers reject an
  unknown schema version before further effects).
- **One archive over the limit — blocks publication.** Design §4.2 table 3
  (resource limits reject before registry access or authentication).
- **Renamed dependency omitted from metadata — blocks publication.** Design
  §7.1 (dependency names and renames must match Cargo's payload; unsupported
  metadata fails before the first upload).
- **Yanked version after upload — blocks completion.** Design §6 table 4
  (`yanked` refuses; yank evidence blocks publication even when bytes match).
- **Mismatched index checksum after upload — blocks completion.** Design §6
  (`identical` requires matching archive digest and index checksum) and §8
  (verification requires matching public bytes and index readiness).

### Manual acceptance-case outcomes at M2 (2026-12-22)

Reviewed against the ADR-017 text as prepared on 2026-12-22 (accepted
2026-12-26, with the Cargo floor amended) and the reconciled design §§2–12.
Each row names the controlling design section.

- **Distinct sibling versions — passes.** Design §8 (per-crate versions; caller
  tag mapping) and §4.1 (`crates` order, `publish_after`) admit a release set
  whose siblings carry different versions; only the admitted archives are named
  by the manifest digest.
- **A successful survey refuses — passes.** Design §6 (`refuse` plan) and §8
  (exit 0 with a structured `refuse` action) make one late conflict or an
  unavailable index block every sibling upload.
- **Substitution — passes.** Design §2.2 invariant 1 and §7.1 (independent
  receipt, private validated snapshot, per-archive digest) block publication on
  a changed producer attempt or a changed archive under the same name.
- **Evidence lost after upload — passes.** Design §2.2 invariant 7 and §8
  (durable reports; finalization requires a successful verify job and a
  complete report) stop finalization and require independent reconciliation.
- **Rehearsal intent — blocks publication.** Design §5 (publication requires
  `intent: release`, a non-null tag, and `verification: verified` for every
  crate).
- **Unknown schema — blocks publication.** Design §4.2 (readers reject an
  unknown schema version before further effects).
- **One archive over the limit — blocks publication.** Design §4.2 table 3
  (resource limits reject before registry access or authentication).
- **Renamed dependency omitted from metadata — blocks publication.** Design
  §7.1 (dependency names and aliases must match Cargo's payload; unexplained
  differences fail before upload).
- **Yanked version after upload — blocks completion.** Design §6 table 4
  (`yanked` refuses; yank evidence blocks publication even when bytes match).
- **Mismatched index checksum after upload — blocks completion.** Design §6
  (`identical` requires matching archive digest and index checksum) and §8
  (verification requires matching public bytes and index readiness).

## Common gates and recovery

At each milestone stage only intended paths. Run sequentially with Bash
`pipefail`. Use the repository scrutineer for gates. Save per-command status
and logs against the staged tree. Review formatting drift before continuing.

```bash
set -eo pipefail
logs=$(mktemp -d /tmp/lading-611.XXXXXX)
for gate in fmt check-fmt typecheck lint test markdownlint nixie; do
  result=0
  make "$gate" 2>&1 | tee "$logs/$gate.log" || result=$?
  printf '%s %s\n' "$gate" "$result" | tee -a "$logs/status"
  if [ "$result" -ne 0 ]; then exit "$result"; fi
done
git diff --check
git diff --cached --check
git status --short
git diff --cached --numstat origin/main
git write-tree
```

Expect zero throughout. Formatting covers Python and Markdown. Type checking
uses ty at Python 3.14. Lint includes Ruff, docstrings, Pylint, Skylos,
duplication and leak checks. Tests include pytest, doctests and workflow
contracts. Markdown lint includes spelling. Nixie checks diagrams. Inspect
skips separately. Missing, interrupted or failed evidence never counts. Review
and stage intended formatting, then repeat on any changed candidate.

Keep each milestone independently reversible. Before commit undo only owned
hunks and preserve evidence. Revert a published planning commit by a normal
revert. After ADR acceptance use the style guide's amendment or supersession
process to preserve history, reopen the roadmap item if warranted and rerun
gates. Never rewrite shared history or attempt registry rollback.

## Tolerances (exception triggers)

Exclude all ExecPlans. Against the recorded baseline use
`git diff --cached --numstat 63703cef`, counting additions plus deletions.
Allow zero code and zero configuration files or lines. Allow three prose files
and 240 lines of churn, covering ADR-017, design and roadmap, including 40
lines for cross-reference repairs. No generated changes. Stop on any overrun,
new dependency, disputed decision, changed interface or contradictory evidence.
Set status to BLOCKED, log the discrepancy and request a ruling. Owner ruling
(2026-12-26): the fourth prose file `docs/contents.md` (one stale ADR-017 index
line, raised by the formal review) is authorized; the 240-line tolerance is
unchanged and still counts ADR-017, design and roadmap only.

## Risks

A moving Cargo default can overstate support. Pin the evidence. A caller may
mistake digest integrity for provenance or upload for completion. Use the
substitution and report-loss cases. A proposal can drift during review. Recheck
the roadmap and ADR at each milestone and never repeat closed work.

## Progress

- [x] 2026-12-22 17:45 UTC. Confirmed open scope, branch and base.
- [x] 2026-12-22 17:48 UTC. Reviewed dependencies and publication boundaries.
- [x] 2026-12-22 20:30 UTC. Obtained explicit plan approval and rechecked the
  branch, base and Rust toolchains.
- [x] 2026-12-22. M1: recorded the five owner dispositions, ran the Cargo
  witness and dependency-edge probes, and passed the manual acceptance cases.
- [x] 2026-12-22. M2: recorded the five 6.1.1 decisions in ADR-017, reconciled
  design §§2–12, corrected the stale #379 reference in roadmap 6.1.3, marked
  6.1.1 complete, and ran the common gates.
- [x] 2026-12-23. Review repairs: tested the seven missing stable releases in
  the range (19 toolchains total), corrected the path-dependency and decoy
  wording in design and ADR-017, added M1 case outcomes, recorded the owner
  directive, and set the status to bare `COMPLETE`.
- [x] 2026-12-26. Owner acceptance and amendment: the owner accepted ADR-017
  with the tiered Cargo floor (1.84.0 single-crate, 1.90.0 multi-crate); probed
  25 stable releases 1.84.0–1.100.1 and recorded the witness; amended ADR-017,
  design §§5, 7.1 and 12, and this plan; reran the common gates.
- [x] 2026-12-26. Assessment repairs: tested the two remaining stable releases
  in the range (1.84.1 and 1.85.1; 27 toolchains total) and recorded them,
  corrected the 1.90.0–1.100.1 count to 19, and reconciled ADR-017 and the
  design to acceptance on 2026-12-26.
- [x] 2026-12-26. Formal-review repairs: converted the ExecPlan's three
  external links to GitHub-flavoured footnotes, and, under the owner's ruling
  in Tolerances, corrected the stale ADR-017 "proposed boundary" entry in
  `docs/contents.md`.

## Surprises & discoveries

The roadmap's active issue reference is stale. The relay prerequisite is
already satisfied. Neither observation establishes release readiness.

Cargo 1.90.0 is the exact floor for multi-package sibling verification: it
stabilized multi-package publishing, and Cargo 1.85.0, 1.88.0, and 1.89.0 fail
the base witness with `no matching package named lading-witness-alpha found`
while every stable release from 1.90.0 through 1.100.1 (19 toolchains) verifies
both siblings. Single-crate packaging has a lower floor: Cargo 1.84.0 through
1.100.1 all package a single crate with
`--config 'registry.default="crates-io"'`, and 1.84.0 is the first release that
always includes `Cargo.lock`. Three single-crate hazards were found and must be
handled: `cargo package --registry` is unstable before 1.90.0; Cargo 1.89.0
does not enforce a `package.publish` list that excludes crates-io under that
registry default; and 1.84.0 orders the normalized manifest's `[lib]` before
`[features]` whereas 1.85.0 onwards reverses them. `cargo package` strips a
path-only development dependency (no publication edge) but rejects a path-only
normal, build, or target-specific dependency before packaging.

`docs/contents.md` described ADR-017 as a "proposed boundary". That index entry
was outside this plan's three-file prose tolerance (ADR-017, design, roadmap)
and was left unchanged at first; the formal review raised it, and the owner
ruled on 2026-12-26 to fix the one line now (see Tolerances). The owner asked
that further out-of-scope prose changes be raised as GitHub issues rather than
folded into this PR.

## Decision log

- 2026-12-22. Wyvern review separated existing provenance from admission.
  Cargo and workflow reviewers separated baseline evidence from later payload
  comparison and receipt policy from deployment pins. This avoids requiring a
  live release to decide the contract for building one.
- 2026-12-22. The owner approved the plan and directed completion; recorded the
  five rows as proposed in ADR-017 with those values. The owner's explicit
  acceptance, with the tiered Cargo floor, followed on 2026-12-26.
- 2026-12-22. Recorded Cargo 1.90.0 as the exact minimum with a tested range
  through 1.100.1, from the witness across twelve toolchains.
- 2026-12-23. After the ExecPlan assessment, tested the seven previously
  untested stable releases in the range (1.91.1, 1.94.1, 1.96.0, 1.96.1,
  1.97.0, 1.98.0, 1.99.0), bringing the matrix to all 19 stable releases; every
  one gave base exit 0 and mismatch exit 101.
- 2026-12-23. Corrected the path-dependency rule to limit the version
  requirement to non-development dependencies, and the archive rule to reject
  selection of a decoy as the root manifest rather than ordinary nested fixture
  manifests.
- 2026-12-23. Left `docs/contents.md` unchanged to stay inside the three-file
  tolerance; its stale "proposed" descriptor is recorded above.
- 2026-12-26. The owner accepted ADR-017 with a tiered Cargo floor: 1.84.0 for
  single-crate release sets and 1.90.0 for multi-crate release sets. Amended
  ADR-017 (amendment banner and `## Amendments`), design §§5, 7.1 and 12, and
  this plan; tested all 27 stable releases 1.84.0–1.100.1 (including 1.84.1 and
  1.85.1) and recorded the single-crate witness, including the 1.89.0
  `package.publish` gap and the 1.84.0/1.84.1 manifest ordering.
- 2026-12-26. Ruling on the formal review's out-of-tolerance finding: the owner
  authorized the one-line `docs/contents.md` ADR-017 status fix and asked that
  any further out-of-scope prose change be raised as a GitHub issue. The
  ExecPlan's three external links became footnotes per the same review.

## Outcomes & retrospective

The 6.1.1 decision is accepted and reconciled across ADR-017, the design, and
the roadmap; roadmap 6.1.1 is marked complete. The owner accepted ADR-017 with
the tiered Cargo floor on 2026-12-26: single-crate publication from Cargo
1.84.0, workspace publication from Cargo 1.90.0. No runtime behaviour, API,
test, or dependency changed, and no publication occurred.

Revision note (2026-12-22). Recorded M1 owner dispositions and Cargo witness,
prepared ADR-017 on the 6.1.1 terms, reconciled the design and roadmap, and
closed 6.1.1. Revision note (2026-12-22, status). Set the header status to
COMPLETE after M1 and M2 passed the common gates on the committed tree; review
and merge remain delivery activity. Revision note (2026-12-23). Recorded the
owner directive, the M1 acceptance-case outcomes, and the completed
19-toolchain matrix; corrected the path-dependency and decoy wording; set the
status to bare `COMPLETE` with its qualifier below the header, per the first
ExecPlan completeness assessment. Revision note (2026-12-26). Recorded the
owner's explicit acceptance of ADR-017 with a tiered Cargo floor (1.84.0
single-crate, 1.90.0 multi-crate), amended ADR-017 with an `## Amendments`
section, reconciled design §§5, 7.1 and 12 and this plan, and recorded the
25-toolchain single-crate witness. Revision note (2026-12-26, assessment
repairs). Added the 1.84.1 and 1.85.1 witness rows (27 toolchains), corrected
the 1.90.0–1.100.1 count to 19, and distinguished the 2026-12-22 proposal dates
from the 2026-12-26 owner acceptance. Revision note (2026-12-26, formal
review). Converted the ExecPlan's external links to footnotes and updated the
`docs/contents.md` ADR-017 entry under the owner's ruling.

[^1]: Cargo
      [package reference](https://doc.rust-lang.org/cargo/commands/cargo-package.html).

[^2]: Cargo
      [registry API](https://doc.rust-lang.org/cargo/reference/registry-web-api.html).

[^3]: Lading [issue #379](https://github.com/leynos/lading/issues/379).
