# Ratify the candidate scope and publication boundary (6.1.1)

Status: DRAFT. Stop for explicit plan approval. Approval permits documentation
work only. It does not accept an architectural decision or authorize a release.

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
Use `firecrawl-mcp` for upstream gaps. Cargo's
[package reference](https://doc.rust-lang.org/cargo/commands/cargo-package.html)
and
[registry API](https://doc.rust-lang.org/cargo/reference/registry-web-api.html)
describe the interfaces. Neither establishes a tested minimum version.

## Context and orientation

The [Lading design](../lading-design.md) and [users' guide](../users-guide.md)
describe today's publisher. Its `publish --expect-digests` bridge still lets
Cargo repackage. Preserve its configuration, opt-in provenance and summary v1.
[Issue 379](https://github.com/leynos/lading/issues/379) closed on 2026-12-05.
The design §5 and roadmap 6.1.3 still describe active work. Reuse suitable Git
observations later. They cannot establish candidate admission by themselves.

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
Set status to BLOCKED, log the discrepancy and request a ruling.

## Risks

A moving Cargo default can overstate support. Pin the evidence. A caller may
mistake digest integrity for provenance or upload for completion. Use the
substitution and report-loss cases. A proposal can drift during review. Recheck
the roadmap and ADR at each milestone and never repeat closed work.

## Progress

- [x] 2026-12-22 17:45 UTC. Confirmed open scope, branch and base.
- [x] 2026-12-22 17:48 UTC. Reviewed dependencies and publication boundaries.
- [ ] Obtain explicit plan approval.
- [ ] M1. Record owner decisions and baseline evidence.
- [ ] M2. Accept and reconcile documents, verify and close 6.1.1.

## Surprises & discoveries

The roadmap's active issue reference is stale. The relay prerequisite is
already satisfied. Neither observation establishes release readiness.

## Decision log

- 2026-12-22. Wyvern review separated existing provenance from admission.
  Cargo and workflow reviewers separated baseline evidence from later payload
  comparison and receipt policy from deployment pins. This avoids requiring a
  live release to decide the contract for building one.

## Outcomes & retrospective

Only the plan is drafted. No Cargo baseline is asserted, no ADR accepted and no
implementation or release performed. Update this record at each milestone.

Revision note (2026-12-22). Initial plan for owner review.
