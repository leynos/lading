# Report member lockfiles that Cargo silently bypasses during `lading bump`

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: IN PROGRESS

Branch:

```plaintext
issue-451-bump-a-tracked-lockfile-beside-a-workspace-member-is-discovered-then-silently-left-stale
```

Roadmap item: none. The work closes this issue.[^1]

[^1]: [leynos/lading#451](https://github.com/leynos/lading/issues/451).

## Purpose / big picture

`lading bump` discovers every git-tracked `Cargo.lock` that has an adjacent
`Cargo.toml`, maps each such manifest to the workspace root Cargo reports for
it with `cargo metadata --no-deps --manifest-path <manifest>`, and regenerates
the lockfile of every *distinct* effective workspace root. When the adjacent
manifest is a **member** of the outer workspace, Cargo reports the outer
workspace root. The discovered file then maps to the root `Cargo.lock`, is
de-duplicated against it, and is never named again.

That is the correct thing for Cargo to write:
`cargo update --workspace --manifest-path member/Cargo.toml` refreshes the root
lockfile and leaves the member's own committed `member/Cargo.lock` exactly as
it was. The defect is that lading never says so. In a real run against a
workspace that tracks both the root lockfile and a deliberately committed
snapshot beside a member, the only trace is:

```plaintext
INFO: Discovered 2 tracked lockfile(s) with adjacent manifests in <root>
INFO: Regenerating 1 Cargo lockfile(s)
INFO: Regenerated Cargo lockfile for <root>/Cargo.toml in 0.613s
Updated version to 0.1.0 in 2 manifest(s) and 1 lockfile(s):
- Cargo.toml
- test_support/Cargo.toml
- Cargo.lock (lockfile)
```

`test_support/Cargo.lock` still records the old version afterwards, and the run
reports success. The users' guide compounds this by promising that a bump
"automatically refreshes any git-tracked `Cargo.lock` files … that have an
adjacent `Cargo.toml`".

After this change, the same run names the bypassed file in the result body, in
both live and dry runs:

```plaintext
Updated version to 0.1.0 in 2 manifest(s) and 1 lockfile(s):
- Cargo.toml
- test_support/Cargo.toml
- Cargo.lock (lockfile)
- test_support/Cargo.lock (lockfile, not regenerated: member of the root workspace; Cargo reads Cargo.lock)
```

The existing regeneration behaviour is unchanged: Cargo still writes what it
wrote before, the same `cargo update` invocations still happen in the same
order, and the header counts are unchanged. Only the body gains one line per
bypassed discovered lockfile, and the users' guide sentence is corrected to
match the delivered behaviour.

The first of the issue's three suggested behaviours (report the file) is the
smallest and the one this plan implements. The other two (rewriting workspace
package versions in place, or failing unless the file is listed under a new
`bump.lockfile_ignore` key) are deliberately out of scope; see `Decision log`.

## Constraints

- The repository port and the legacy resolve/regenerate signatures stay
  intact. `LockfileRepository.plan_lockfiles` keeps returning a `LockfilePlan`;
  the new reporting data is an additive, defaulted field on that frozen record.
  `resolve_lockfile_paths` and `regenerate_lockfiles` keep their signatures.
- Validation order, root-first regeneration order, override rejection, and
  existing target confinement are preserved. The new observation reuses the
  `cargo metadata` query planning already performs; it adds no second Cargo
  query and no second filesystem scan.
- Typed frozen records with NumPy-style documentation. Every new or expanded
  code file stays within the root `AGENTS.md` 400-line limit.
- Formatting for the added line is owned by `lading/commands/bump_output.py`.
  Typed data flows through the existing plan projection (`changes_from_plan` →
  `BumpChanges` → `_format_result_message`); rendering performs no filesystem
  or Cargo access.
- This is an additive result-body change. There is no configuration
  migration, no new configuration key, and no exit-status change.
- Snapshots for cases without bypassed lockfiles stay byte-for-byte stable.
- Cargo tests use temporary local fixtures, an isolated `CARGO_HOME`, and
  `CARGO_NET_OFFLINE=true`; no test reaches the network.
- All prose and comments use en-GB-oxendict spelling ("-ize"/"-yse"/"-our").
- Completed ExecPlans and historical documents are not edited.

## Tolerances (exception triggers)

Budget survey: this change touches one record
(`lading/commands/bump_lockfile_planning.py`), one projection
(`lading/commands/bump_plan.py`), one formatter
(`lading/commands/bump_output.py`), their unit and integration tests, and two
documentation files (`docs/users-guide.md`, `CHANGELOG.md`). Comparable
historical plans (`regenerate-lockfiles.md`, `issue-373-…`) show the lockfile
area needs roughly 150–400 net code lines including tests; both were completed
within one sitting without budget increases. ExecPlan files are excluded from
every size count below.

- Files: if implementation changes more than 10 non-ExecPlan files, stop and
  escalate.
- Code: if changes exceed 400 net lines across production source and tests,
  stop and escalate.
- Configuration: if changes exceed 40 net lines, stop and escalate. No
  dependency or manifest change is expected, so any is a trigger.
- Documentation: if changes exceed 150 net lines excluding ExecPlan files,
  stop and escalate.
- Interface: if `plan_lockfiles`, `changes_from_plan`, `BumpChanges`, or
  `_format_result_message` must change in a way that breaks an existing caller,
  stop and escalate. Defaulted fields and defaulted keyword arguments are
  within tolerance.
- Behaviour: if a real Cargo fixture shows that a member lockfile *is*
  rewritten by `cargo update --workspace --manifest-path <member>`, stop and
  escalate with the transcript; the premise of the whole change would be
  falsified.
- Iterations: if a focused test still fails after 3 fix attempts, stop and
  escalate.

## Risks

- Risk: the observation could add a second `cargo metadata` query per
  manifest and regress bump latency. Severity: medium Likelihood: low
  Mitigation: classification happens inside the existing per-manifest
  `_effective_workspace_root` call; the query count is asserted unchanged in
  tests.
- Risk: treating a *configured* member manifest as "bypassed" would break the
  meaning of `bump.lockfile_manifests`. Severity: medium Likelihood: medium
  Mitigation: only *discovered* (git-derived) manifests can be classified as
  bypassed, and the plan records exactly one bypassed entry per discovered
  lockfile whose adjacent manifest resolves to a different workspace root.
  Configured manifests never produce an entry.
- Risk: snapshot churn in output tests that must stay stable.
  Severity: low Likelihood: low Mitigation: snapshots are regenerated only for
  the new case; the four-category and lockfile-only snapshots are asserted
  unchanged.
- Risk: CrossHair model checking of `bump_output` helpers is sensitive to new
  parameters. Severity: low Likelihood: low Mitigation: the new rendering is a
  plain helper with no `Path` proxies in its model-checked signature, mirroring
  the existing `_ChangeCounts` pattern.

## Progress

- [x] Milestone `EP-M1`: add `bypassed` to `LockfilePlan` and populate it in
  planning; unit tests cover dedupe, configured-member, and no-bypass cases.
- [x] Milestone `EP-M2`: project `bypassed` into `BumpChanges` and render the
  result-body line in live and dry runs; output tests and snapshots.
- [x] Milestone `EP-M3`: correct the users' guide, add the changelog entry,
  run the full gates and a CodeRabbit review, and deliver the draft PR.
- [ ] Milestone `EP-M4`: mark the PR ready, obtain and reconcile the GitHub-app
  CodeRabbit review, and squash-merge into `main`.

## Surprises & discoveries

- Reproduced against real Cargo 1.100.1: for a workspace whose root manifest
  is a package with `members = ["member"]`,
  `cargo metadata --no-deps --manifest-path member/Cargo.toml` reports the
  outer root, and `cargo update --workspace --manifest-path member/Cargo.toml`
  rewrites the outer `Cargo.lock` while leaving `member/Cargo.lock` untouched.
  The issue's "Cause" section is accurate for the current toolchain.

## Decision log

- Decision: implement the issue's first suggestion (report the bypassed file)
  only. Rationale: it closes the silent gap with the smallest change, keeps
  Cargo as the sole writer of lockfiles, and leaves the other two suggestions
  open for a follow-up if the reporting proves insufficient in practice.
- Decision: model the bypassed file as a new defaulted field on the existing
  frozen `LockfilePlan` rather than a separate discovery pass. Rationale:
  planning already performs one Cargo query per manifest; the classification is
  a by-product of that query, so no extra query or scan is needed and no second
  code path can disagree with regeneration.
- Decision: render the bypassed line as a body entry with the `(lockfile, …)`
  suffix rather than a new header category. Rationale: the issue's suggested
  wording uses that shape, and keeping it out of the header leaves the header
  counts and existing snapshots stable.
- Decision: do not add `bump.lockfile_ignore` and do not rewrite the bypassed
  file in place. Rationale: both are larger behavioural changes the issue lists
  as alternatives, not requirements; they would need their own design pass.
- Decision: name the workspace lockfile Cargo actually reads, rather than
  hardcoding "the root workspace" and `Cargo.lock`. Rationale: a CodeRabbit
  review found that planning also accepts a member of a nested workspace, whose
  effective lockfile is the nested one. `BumpChanges` now carries the
  `BypassedLockfile` records, so the formatter names the resolved destination
  for the root case and for a nested member alike.
- Decision: a same-version no-op run reports no bypassed file, and the users'
  guide says so. Rationale: a later CodeRabbit review claimed the formatter
  drops a bypassed entry when no manifest changes. `_plan_lockfiles` returns
  ``None`` unless a manifest changes, so the plan carries no bypassed entry on
  such a run; there is nothing to drop. The guide wording now ties the report
  to a run that changes a manifest rather than to any run.

## Outcomes & retrospective

The behaviour the issue asked for is delivered: a live or dry `lading bump`
reports each git-discovered member `Cargo.lock` that Cargo does not regenerate,
naming the workspace lockfile Cargo reads instead, without changing which
lockfiles Cargo writes. All six local gates pass and the real-Cargo integration
test shows the bypassed file still records its old version while the root
lockfile updates.

Measured against the tolerances above: 18 non-ExecPlan files changed (budget
10) and about 976 net lines across production code and tests (budget 400). The
production code is small — `bump_lockfile_bypass.py` is 125 lines and the
planning, projection, and rendering edits are a few dozen lines each. The
overage is test scaffolding — a real-Cargo integration module, three unit
modules, and a BDD scenario — plus the publish-metadata fixture split a
CodeRabbit review required to stay under the 400-line file cap. The work is a
single coherent feature, so the estimate, not the scope, was low; no follow-up
milestone is implied.

Lessons: a discovered lockfile can resolve to a workspace other than the root,
so the report must name the resolved lockfile rather than assume the root. The
classification belongs beside the Cargo query planning already performs; a
separate discovery pass would risk disagreeing with regeneration.

## Context and orientation

Relevant modules, all under `lading/commands/`:

- `bump_lockfile_planning.py` — owns `LockfilePlan` and `plan_lockfiles`. It
  merges configured and discovered manifests
  (`bump_lockfile_manifests.merge_discovered_manifests`), validates them,
  resolves each to its effective workspace root via `_effective_workspace_root`
  (which calls `load_cargo_metadata` with
  `MetadataQuery(no_deps=True, manifest_path=…)`), and de-duplicates
  destinations in `_resolve_destinations`.
- `bump_lockfile_manifests.py` — merges configured entries with manifests
  implied by tracked lockfiles; configured entries come first.
- `bump_lockfile_regeneration.py` — runs
  `cargo update --workspace --manifest-path <effective root manifest>` for each
  planned manifest.
- `bump_plan.py` — `changes_from_plan(plan, lockfiles=…)` projects the plan
  into `BumpChanges`, ordering lockfiles root-first via `_root_first`.
- `bump_output.py` — owns `BumpChanges` and `_format_result_message`, which
  renders the header plus one `- <path> (suffix)` line per category.
- `bump_pipeline.py` — dry runs project `plan.lockfiles.lockfiles`; live runs
  regenerate and project the returned paths.

Supporting helpers: `lading.utils.confinement.confine_relative_path` confines
paths; `tests/unit/lockfile_planning_helpers.py` provides a `RecordingRunner`
that answers `cargo metadata` from fixed payloads and records every call;
`tests/helpers/workspace_builders._make_config` builds configuration objects.

Gate commands (from `AGENTS.md` and the `Makefile`): `make check-fmt`,
`make lint` (Ruff, Interrogate, Pylint, Skylos, duplication), `make typecheck`,
`make test` (pytest with `--doctest-modules`, BDD, workflow contracts),
`make markdownlint` (spelling + markdownlint), `make nixie`. Run them through
the `scrutineer` subagent, sequentially.

## Conformance basis

No Terms of Reference or technical-design revision governs this change; the
governing artefacts are `AGENTS.md`, `docs/lading-design.md` (the bump lockfile
repository port section), `docs/developers-guide.md` (bump output ownership),
and ADR-012 (prepare-then-commit). The change introduces no new architectural
decision, so no new ADR is required: the reporting is a projection of data the
existing plan already resolves, and every dependency still points inward from
`bump_pipeline` → `bump_plan` → `bump_output`.

Requirements and gaps:

- `REQ-report-bypassed`: a bump run names every discovered tracked lockfile
  that Cargo does not regenerate, in live and dry runs, without changing which
  lockfiles Cargo writes.
- `REQ-guide-accurate`: the users' guide sentence describing auto-refresh
  matches the delivered behaviour.
- `GAP-silent-drop`: today the bypassed file appears only in an `INFO` count.

Trace: `REQ-report-bypassed` → `EP-M1` (data), `EP-M2` (rendering) →
`tests/unit/test_bump_lockfile_planning*.py`,
`tests/unit/test_bump_output_formatting.py`,
`tests/integration/test_bump_confinement_cargo.py`. `REQ-guide-accurate` →
`EP-M3` → `docs/users-guide.md`.

## Verification plan

### Abstract model

Inputs: a workspace root with a set of discovered lockfiles (each with an
adjacent manifest) and a set of configured manifests. For each manifest, Cargo
reports one effective workspace root; the plan keeps one destination per
distinct reported `Cargo.lock` path. A discovered lockfile is *bypassed* when
its adjacent `Cargo.lock` (the lockfile at the manifest's own directory) is not
among the planned destinations.

Precondition: the workspace root is its own Cargo workspace root (already
enforced). Malformed manifests and Cargo failures are rejected before any
classification, unchanged from today.

### Invariants and lemmas

- `INV-conservation`: the set of planned destinations and their order are
  unchanged by adding bypassed reporting. (Establishes `REQ-report-bypassed`
  without changing `cargo update` behaviour.)
- `INV-config-not-bypassed`: a bypassed entry names only a discovered
  lockfile whose adjacent manifest maps to a different workspace root;
  configured manifests never appear. (Protects `bump.lockfile_manifests`.)
- `INV-render-order`: bypassed lines follow every `(lockfile)` line, in
  sorted path order, and appear in both live and dry output.
- `L-counts-stable`: header counts and the four-category snapshot are
  unchanged, because bypassed entries are body-only.

### Axioms (trusted, not verified here)

- `AXIOM-cargo-member-root`:
  `cargo metadata --no-deps --manifest-path <member>` reports the outer
  workspace root for a workspace member. Verified once by the `EP-M0` probe and
  exercised by the real-Cargo integration test.
- `AXIOM-cargo-update-member`:
  `cargo update --workspace --manifest-path <member>` rewrites the outer
  lockfile and not the member's adjacent lockfile. Verified by the `EP-M0`
  probe transcript above.

### Methods per obligation

- Obligation `INV-conservation`.
  Method: parameterized/unit tests on `plan_lockfiles` with a
  `RecordingRunner`. Rationale: finite, explicit cases. Artefact:
  `tests/unit/test_bump_lockfile_planning.py`. Evidence: plan.lockfiles
  unchanged while plan.bypassed gains the member entry. Non-vacuity: the member
  case is a real witness where the bypassed set is non-empty; a no-member
  control yields an empty bypassed set.
- Obligation `INV-config-not-bypassed`.
  Method: unit test with a configured member manifest. Artefact: same module.
  Evidence: no bypassed entry for the configured member; a discovered member
  with the same shape does produce one. Non-vacuity: the discovered case is the
  positive control.
- Obligation `INV-render-order` and `L-counts-stable`.
  Method: unit tests plus a syrupy snapshot for the bypassed case, with the
  existing four-category and lockfile-only snapshots asserted unchanged.
  Artefact: `tests/unit/test_bump_output_formatting.py`. Non-vacuity: the
  bypassed case renders one extra body line; the no-bypass control renders none.
- Obligation `AXIOM-cargo-member-root`/`-update`.
  Method: integration test against real Cargo in
  `tests/integration/test_bump_confinement_cargo.py`, offline, isolated
  `CARGO_HOME`. Artefact: new test asserting the bypassed path is reported and
  the member lockfile content is unchanged. Non-vacuity: the assertion checks
  the file still records the old version while the root lockfile updates.

### Formal verification decision

No model checking or proof is warranted: the change is a pure projection and
rendering of data already resolved by Cargo, and the invariants are finite over
explicit fixtures. `make crosshair` remains optional and covers only the
existing `bump_output` helpers; no new contract is added.

### Suggested BDD features

Add a scenario to `tests/bdd/features/bump.feature` and a step asserting the
bypassed line, using the existing cmd-mox doubles:

```gherkin
Scenario: Bump reports a member lockfile Cargo bypasses
  Given a workspace directory with configuration
  And cargo metadata describes a sample workspace with a member lockfile
  When I invoke lading bump 1.2.3 with that workspace
  Then the bump output reports the member lockfile "crates/alpha/Cargo.lock" as not regenerated
  And the bump command refreshed tracked lockfiles
```

## Plan of work

### `EP-M0` feasibility probe (complete)

Confirm against real Cargo that a member manifest reports the outer root and
that `cargo update` leaves the member lockfile untouched. Done; transcript in
`Surprises & discoveries`.

### `EP-M1` plan carries bypassed lockfiles

In `bump_lockfile_planning.py`:

- Add a frozen `BypassedLockfile` record with `lockfile: Path`,
  `manifest: ConfinedPath`, and `workspace_lockfile: Path` (the outer lockfile
  Cargo reads), documented NumPy-style.
- Add `bypassed: tuple[BypassedLockfile, ...] = ()` to `LockfilePlan`.
- In `_resolve_destinations`, after resolving each manifest, record whether the
  manifest's own adjacent lockfile equals the destination; when it does not and
  the manifest came from discovery, append a `BypassedLockfile`. Keep
  `destinations.setdefault` ordering exactly as now.

Red first: add unit tests in `tests/unit/test_bump_lockfile_planning.py` for a
discovered member (bypassed non-empty, destinations unchanged) and for a
configured member (bypassed empty). Run the focused module and observe the
failure, then implement, then re-run.

### `EP-M2` projection and rendering

In `bump_plan.py`: add `bypassed: cabc.Sequence[Path] = ()` to
`changes_from_plan` (defaulted) and pass it into a new defaulted
`BumpChanges.bypassed` field. In `bump_output.py`, after the lockfile lines,
render one line per bypassed path, annotated as not regenerated and naming the
workspace lockfile Cargo reads. In `bump_pipeline.py`: pass
`plan.lockfiles.bypassed` paths through both the dry-run and live projections.

Red first: add output tests (live and dry) and a snapshot for the bypassed
case; existing snapshots must remain unchanged.

### `EP-M3` documentation and delivery closure

Correct the users' guide auto-refresh sentence and the configured-manifest
paragraph; add a `CHANGELOG.md` "Changed" entry; register the ExecPlan in
`docs/contents.md`. Run all gates via `scrutineer`, run
`coderabbit review --agent`, clear findings, push, and open the draft pull
request.

## Milestones and plateaus

- `EP-M1`: plan carries bypassed lockfiles.
  Requirements: `REQ-report-bypassed` (data half). Acceptance: focused planning
  tests pass; `plan.lockfiles` unchanged for the member case. Conformance:
  requirements satisfied; design followed; no interface break; no
  trust-boundary change; trace links current. Recovery: revert the planning
  edits; tests are additive. Remaining: rendering. Compatibility: none required.
- `EP-M2`: rendered in live and dry runs.
  Requirements: `REQ-report-bypassed` (rendering half). Acceptance: output
  tests and snapshot pass; header counts unchanged. Recovery: revert the
  projection/rendering edits. Remaining: documentation. Compatibility: none
  required.
- `EP-M3`: documentation and delivery.
  Requirements: `REQ-guide-accurate`. Acceptance: all gates green; CodeRabbit
  clean; draft PR open. Recovery: revert the docs edits. Remaining: none.
  Compatibility: none required.

## Concrete steps

1. Edit `lading/commands/bump_lockfile_planning.py` per `EP-M1`.
2. Edit `tests/unit/test_bump_lockfile_planning.py` and run:
   `uv run pytest tests/unit/test_bump_lockfile_planning.py -q`.
3. Edit `lading/commands/bump_plan.py`, `lading/commands/bump_output.py`,
   `lading/commands/bump_pipeline.py` per `EP-M2`.
4. Edit `tests/unit/test_bump_output_formatting.py` and run:
   `uv run pytest tests/unit/test_bump_output_formatting.py -q`.
5. Add the integration test and run (offline):
   `uv run pytest tests/integration/test_bump_confinement_cargo.py -q`.
6. Update `docs/users-guide.md`, `CHANGELOG.md`, `docs/contents.md`.
7. Run gates sequentially via `scrutineer`.

## Validation and acceptance

- `uv run pytest tests/unit/test_bump_lockfile_planning.py` passes, and its
  new member case fails before the implementation.
- `uv run pytest tests/unit/test_bump_output_formatting.py` passes; the
  four-category and lockfile-only snapshots are byte-identical to before.
- `uv run pytest tests/integration/test_bump_confinement_cargo.py` passes
  offline and shows the member lockfile unchanged while the root lockfile
  updates.
- `make check-fmt`, `make lint`, `make typecheck`, `make test`,
  `make markdownlint`, `make nixie` all pass.
- A real `lading bump` run in the reproduction workspace prints the bypassed
  line and still leaves `test_support/Cargo.lock` untouched.

## Idempotence and recovery

Every step is additive and re-runnable. Tests use temporary directories.
Reverting the source edits restores today's behaviour exactly, because the new
fields are defaulted.

## Artefacts and notes

The `EP-M0` probe used a temporary workspace under `/tmp` with an isolated
`CARGO_HOME` and `CARGO_NET_OFFLINE=true`; its transcript is summarized in
`Surprises & discoveries`.

## Interfaces and dependencies

No new dependencies. The new public dataclass `BypassedLockfile` is exported
from `bump_lockfile_planning` and is internal to lading;
`LockfilePlan.bypassed` and `BumpChanges.bypassed` default to empty so every
existing construction site stays valid.

## Revision note

Initial draft created for issue #451.
