# 5.3.2 Migrate capture-oriented direct-subprocess test invocations

Status: Approved 2026-12-22. Implementation complete, pending integration.

## Purpose / big picture

Adopt Cuprum for every external command Lading launches. First finish the
production paths under test. Then move the tests themselves, including setup
and teardown. Success means **zero direct calls to subprocess functions or
methods** in repository-owned executable code, with Lading's workflows intact.

The owner rejected D6. There is no fixture exemption. Cuprum's own suite covers
its correctness. Exercise Lading's behaviour here and feed concrete findings
about Cuprum's utility, ergonomics, performance and capabilities back upstream
as they arise.

**Approved 2026-12-22.** The owner approved the two-phase plan and directed
implementation to begin. Phase 1 and phase 2 proceed within the tolerances
below; the roadmap[^1] is updated only when the acceptance criteria are met.

## Constraints

Keep production policy behind `CommandRunner`. Use native Cuprum operations and
test-only catalogues for test commands. Keep real child processes where the
scenario needs them. Never hide a direct call in another helper, shell string
or subprocess-shaped compatibility layer. Remove subprocess result and
exception types from migrated helpers and update consumers atomically.

Exclude dependency internals, the Cargo shim's `os.execvp` process replacement,
release publication, version changes and unrelated refactoring. Preserve the
pin, lockfiles, distribution reproducibility and versioned adapter contracts.
No user-visible change is intended. Stop for owner review if one is needed,
including migration guidance in the users' guide[^2].

## Tolerances (exception triggers)

Exclude ExecPlans from all size limits. Phase 1 defaults to no production edits
given the merged adoption. Allow one residual path and its callers and tests
per change. In phase 2 limit each change to one fixture family and its
consumers. Keep code files within 400 lines. Allow zero configuration or
dependency changes. Limit documentation to the roadmap, design, developers'
guide and one decision record for the policy change. If a larger change, new
public interface or dependency is necessary, record the reason, options and
impact here and stop for owner approval.

## Risks

Changing the launcher can silently reintroduce parent credentials, truncate
diagnostics, bind a real tool instead of a stub or strand a child. Check the
child's observations and cleanup. An unsupported operation triggers the
capability review below. Missing tools, skipped cases and unresolved calls
block the affected milestone.

## Progress

- [x] 2026-12-22 17:43 UTC. Confirmed the branch base and selected 5.3.2.
- [x] 2026-12-22 20:24 UTC. Replaced the retention proposal following owner
  rejection and expert review of the two-phase rollout.
- [x] 2026-12-22 21:35 UTC. Owner approved the revised plan and directed
  implementation to begin.
- [x] 2026-12-22 22:28 UTC. Phase 1 inventory confirmed zero production
  direct calls; the production adapter in `lading/runtime/subprocess_runner.py`
  remains the only spawn site. No production edits were needed.
- [x] 2026-12-22 22:28 UTC. Phase 2 group 1 migrated the six seeding paths
  (`tests/bdd/steps/test_common_steps.py`, `tests/helpers/gh_stub.py` with its
  wheel upload consumers, `tests/integration/test_cargo_shim_cli.py`,
  `tests/integration/test_lockfile_discovery.py`,
  `tests/workflow_contracts/test_lint_target.py`) onto the test-only cuprum
  catalogue. `tests/helpers/test_commands.py` now returns Cuprum's native
  `CapturedResult`; checked fixture setup uses `run_checked`.
- [x] 2026-12-27. The remaining capture consumers passed the seven gates in
  `/tmp/lading-532.6SarNn30` on top of `5d9b3810` (3,464 passes, 31 skips, 149
  snapshots). The verbose test log records the selected cases.
- [x] Phase 1. Finish production execution under test.
- [x] Group 2. Published `9ab57f5b` after the seven gates in
  `/tmp/lading-532.z5L4vCQf` and review repairs. Merged main at `31804c0c` in
  `043ae818`, preserving Make's directory suppression flag. The integration
  gates passed in `/tmp/lading-532.YZ0TAMxe`.
- [x] Group 3. The 12 staging cases passed before migration. Two new readiness
  tests failed without the helper. All 14 passed with the owned handle,
  including the missing-marker check that verifies the child PID is gone.
- [x] Phase 2. Migrate test commands and resolve every remaining direct call.

- [x] 2026-12-27. The hosted assessment exposed parent-path binding and a
  missing credential witness. The new recording-stub regression failed when the
  parent stub ran. Resolve each executable against the child's working
  directory and search path without caching. Plant both synthetic tokens before
  the standalone upload and inspect every recorded call. Shortening the Cargo
  fixture docstring brought its module below 400 lines.

- [x] The next assessment identified one explicit parent binding. Lockfile
  setup must select Git before narrowing the child's search path. The new test
  failed when the host Git bypassed the selected fixture. Both uploader modes
  now exercise a planted parent tag, output path and step summary. The
  recording child observes variable names only. All 40 focused cases passed in
  `/tmp/l532-actions-green`.

- [x] A relative parent search path reproduced a misplaced Git binding.
  Capture the absolute parent selection before switching to the repository
  directory. The lockfile regression covers both path forms. Apply the same
  rule to explicit Git selections for provenance and Markdown formatting.

## Surprises & discoveries

The phase introduction predates PR #453[^3]. That change adopted beta3 and
removed Plumbum. The historical beta1 wheel smoke and beta2 policy probes do
not qualify a beta3 wheel, another platform or a final 0.2.0 release.

## Decision log

- 2026-12-27. The owner approved retiring the benchmark and archiving the
  Cyclopts probe with updates to both reproduction guides. The benchmark needs
  the deleted backend for its comparison and the fixed Cyclopts base predates
  Cuprum. Preserve the originals at `6cc0fda3` and `9b1a2dbb` respectively.
  Keep the benchmark directory for the docstring gate.

- 2026-12-22. The first draft proposed retaining direct fixture launches
  under D6. The owner rejected that interpretation. Independent observations of
  Lading remain possible when Cuprum launches the child.
- 2026-12-22. Architecture and test reviewers recommended separate phase
  inventories and lifecycle checks. A capability gap blocks adoption until
  resolved. It cannot authorize a fallback.
- 2026-12-22. Owner approved the revised two-phase plan. Implementation
  begins with the production inventory; no production spawn site remains
  outside the cuprum adapter.
- 2026-12-22. `tests/helpers/test_commands.py` now returns Cuprum's
  `CapturedResult` instead of a tuple, and provides `run_checked` for fixture
  setup that must stop on a non-zero exit. The helper is the single test-only
  catalogue boundary; each migrated consumer updates its annotations and
  assertions atomically and drops subprocess result types.
- 2026-12-22. Group 1 focused evidence: 39 passed for
  `test_cv005_wiring.py`, `test_gh_stub_helper.py`, and the two uploader e2e
  modules; 20 passed for the Cargo shim, lockfile discovery, and lint-target
  contracts; 149 passed for `tests/bdd`; 18 passed for
  `test_cmd_mox_integration.py`.

## Outcomes & retrospective

The second capture group uses the same catalogue for CLI entry points, Git
provenance and worktree setup, documentation examples, Markdown discovery,
Pylint, Make, workflow Bash steps and lock checks. The child keeps its supplied
environment and working directory. Checked setup stops on failure and callers
inspect native exit codes for deliberate failures.

The first group covered `tests/bdd/steps/test_common_steps.py`,
`tests/helpers/gh_stub.py`, `tests/e2e/helpers/wheel_upload.py`,
`tests/e2e/test_upload_release_wheels_cli.py`,
`tests/e2e/test_upload_release_wheels_span.py`,
`tests/bdd/steps/test_release_wheel_upload_steps.py`,
`tests/unit/test_gh_stub_helper.py`, `tests/integration/test_cargo_shim_cli.py`,
`tests/integration/test_lockfile_discovery.py`, and
`tests/workflow_contracts/test_lint_target.py`.

The staging lock and termination fixtures share a readiness marker and native
Cuprum handle. SIGTERM is sent after the copy starts or finishes. The process
must die by signal within ten seconds. An unhandled termination leaves the copy
behind. The lock probe observes release after teardown.

The focused logs in `/tmp/l532focused` record 149 matching BDD identifiers, 18
CmdMox passes, 15 uploader passes, three Cargo shim and three lockfile cases,
14 lint-target cases, 90 end-to-end and integration cases, 2,838 unit cases,
four Pylint cases and 14 staging cases. No focused witness skipped. After
integrating main, CodeGraph indexed 626 files. Import and pattern matches were
checked against the tracked sources, including inline commands. An independent
syntax scan of 621 Python files found no subprocess imports. No direct calls or
missing Cuprum capability remained.

## Context and orientation

At `63703cef1bedc4bc7b511419e6044025222f2626`, 5.2.1 and 5.3.1 are checked.
Credit the production adapter, release uploader and two converted Plumbum
helpers. The six paths below seed the capture work. The separate 5.3.3 SIGTERM
scenario also counts towards zero. Keep its tracking distinct. The earlier
adoption was broader than a single fixture change. No comparable budget
revision history was established, so size changes by caller family.

## Conformance basis

Read issue #450[^4] with its adoption plan[^5] and design §7.6[^6] for
historical context. The beta assessment[^7] §§2, 4 and 7 supply historical
checks. Keep §6.7 extensions separate. Use the developers' guide[^8] for local
conventions, CmdMox guide[^9] for isolation and Cuprum guide[^10] for the
adopted adapter. Preserve the recorded `0.2.0b3` selection across dependency
paths.

Use `execplans` to maintain this record, `codegraph-mcp` to trace consumers,
`hexagonal-architecture` to distinguish port from fixture, and `python-router`
to select executable evidence. Use `firecrawl-mcp` only for unresolved external
facts.

## Verification plan

### Abstract model and invariants

Given a bound executable, argument vector, working directory and child
environment, observe either a spawn error or an exit with separate captured
streams. A checked setup failure must stop setup. An unchecked negative case
must expose its exit and diagnostics. Explicitly removed keys must be absent in
the child even if present in the parent. Verify the actual child records and
filesystem effects independently of the adapter. A zero exit alone cannot
establish these properties.

### Methods per obligation

Run these commands from the root after approval. Require exit zero for each
pytest invocation, including the cases that expect child failure. Compare
collection with the verbose run and retain the actual scenario names.

```bash
uv run --locked pytest --collect-only -q tests/bdd
uv run --locked pytest -vv -rs tests/unit/test_cmd_mox_integration.py
uv run --locked pytest -vv -rs tests/bdd
uv run --locked pytest -vv -rs tests/e2e/test_upload_release_wheels_cli.py
uv run --locked pytest -vv -rs tests/integration/test_cargo_shim_cli.py
uv run --locked pytest -vv -rs tests/integration/test_lockfile_discovery.py
uv run --locked pytest -vv -rs tests/workflow_contracts/test_lint_target.py
```

Use `test_cmd_mox_runner_executes_via_ipc` to check the CmdMox server response
through inter-process communication with deterministic expectations. Require
matching arguments and decoded output without a live external service. Also
exercise the real child processes below.

- `tests/bdd/steps/test_common_steps.py` runs `_run_cli` through
  `sys.executable -m lading.cli --workspace-root` with the fixture workspace
  and scenario arguments. Require the repository root as child working
  directory, isolated environment, separate text streams, inspectable success
  and failure exits and temporary `CARGO_HOME` cleanup on both paths.
- `tests/e2e/test_upload_release_wheels_cli.py` runs the uploader with
  `run_repository_upload`. Require no release mutation in repository mode. In
  `test_a_failing_gh_fails_the_step`, require stub exit 1 to fail the step and
  preserve the HTTP 422 diagnostic in the uploader's error line.
- `tests/integration/test_cargo_shim_cli.py` binds fake Cargo on `PATH`.
  Check the JSON argument vector, including option values, insertion before
  `--` and unchanged trailing arguments. A misplaced flag must fail equality.
- `tests/integration/test_lockfile_discovery.py` uses checked Git setup in a
  temporary repository. Require `test_discovery_ignores_untracked_lockfiles` to
  select the staged crate and exclude the untracked one. Require an error
  outside a Git repository.
- `tests/workflow_contracts/test_lint_target.py` clears inherited Make and
  `DOCSTRING_*` settings. Inspect `_make_docstrings` for non-zero exits and the
  generated package through real Interrogate. Require success for full coverage
  and a failing target with captured diagnostics for missing docs.
- `tests/helpers/gh_stub.py` is exercised through the uploader and
  `tests/bdd/steps/test_release_wheel_upload_steps.py`. Check the recorded
  arguments and presence flags from `GhStub.calls()`. With a synthetic parent
  `GH_TOKEN`, require `then_gh_saw_no_credentials` to observe neither
  `GH_TOKEN` nor `GITHUB_TOKEN` and an empty configuration. Check each
  deliberately omitted GitHub variable at its own child boundary.

### Formal verification decision

The operating system and installed tools are external premises. No new axiom,
algorithm, state transition or output family is introduced. Existing pytest,
pytest-bdd and end-to-end observations give sampled evidence. No new syrupy
snapshot, Hypothesis model, CrossHair check, Rust extension, Kani harness or
Verus proof would establish real process isolation. The `kani` and `verus`
skills informed this decision. There is no separate proof or host gate.
Foreground relay, truncation, deadlines, spawn and domain error mapping stay
with existing runner regression tests in `make test`. These small captured
outputs cannot qualify those behaviours independently.

## Plan of work

### Inventory and acceptance method for both phases

Record `git rev-parse HEAD` and `git status --short`. Refresh CodeGraph with
`codegraph_reindex_workspace`. Use `codegraph_find_by_imports` for `subprocess`
and `codegraph_search_by_pattern` with pattern `subprocess` and scope `any`.
Check index coverage, paginate or narrow any capped results and follow aliases,
imported functions, process handles and their methods through callers. Include
generated executable bodies, inline Python in build and workflow commands,
scripts and test support outside `tests/`. Inspect unindexed inputs through
CodeGraph before claiming completeness. If coverage cannot be established,
report the blind spots and keep the phase open.

Classify by purpose. Record each owning path, caller, operation, executable,
environment, working directory, output and failure policy, and disposition.
Distinguish executable calls from documentation, inert references and
dependency internals. Repeat after each migration. A filename such as
`subprocess_runner.py` proves nothing about the backend.

Run the relevant existing cases before and after each change. For uncovered
Lading behaviour, add a focused regression first and demonstrate that it
detects the wrong outcome before fixing it. Avoid duplicating passing tests.

### Phase 1. Production code under test

Trace all production launchers including scripts and release entry points.
Follow `lading/runtime/subprocess_runner.py` into `_run_through_cuprum`. Reuse
the existing scoped catalogue and native command construction behind the port.
Preserve the standalone uploader's existing Cuprum boundary. Migrate only
surviving direct execution. If none remains, record the result and proceed
without rewriting completed work.

Run the CmdMox, BDD and uploader commands above and the full gates below. Check
executable binding, environment and working directory through real consumers.
Require separate captured streams, existing truncation indicators, timely
foreground relay, bounded deadlines and cleanup. Exercise unknown program
rejection before spawn, a missing bound executable and a child returning
non-zero. Preserve their distinct preparation, spawn and exit outcomes and
domain diagnostics. Require zero production calls before phase 2.

### Phase 2. Tests utilizing external commands

1. **Capture and checked setup.** Start with the six paths above. Reuse
   the 5.3.1 test catalogue pattern. Bind the interpreter, Git, Make, Bash,
   fake Cargo and stub `gh` only where needed. Use scoped native Cuprum
   commands with structured arguments, explicit working directories and the
   intended complete child environment. An overlay that restores deleted
   variables fails the contract. Fail immediately on checked setup errors.
   Inspect native results for deliberate failures. Keep output complete where
   assertions consume JSON or diagnostics. Run all focused commands above.
2. **Remaining test consumers.** Migrate each additional family found by
   inventory, including generated scripts and teardown. Check clean and publish
   CLI outcomes, Git provenance, Markdown fixtures, guide examples, Pylint
   diagnostics and stub isolation with the first three commands below. Compare
   successful and rejected cases with their pre-change outcomes.
3. **Live processes.** Coordinate the separate 5.3.3 work here. Inspect
   `_staged_process`, `_start_holder` and `_probe_in_use`. Verify that the
   pinned API can start a child, observe readiness, target the correct process
   with SIGTERM and collect it within the existing deadline. Preserve lock
   contention while held and availability after release. Require staging
   cleanup, bounded failure cleanup and no surviving child. Run the final
   command below. A synchronous wait that prevents signalling is insufficient.

```bash
uv run --locked pytest -vv -rs tests/e2e tests/integration
uv run --locked pytest -vv -rs tests/unit
uv run --locked pytest -vv -rs tests/test_pylint_tier_contract.py
uv run --locked pytest -vv -rs tests/e2e/test_staging_cleanup_on_termination.py tests/unit/test_staging_lock.py
```

### Capability review

For every residual call, name the operation that prevents adoption. Check the
pinned guide and reproduce the smallest failing case on the pin. Distinguish
local misuse, documentation friction, performance regression and missing
capability. For timing concerns compare the same command, input and host before
and after with warm and cold setup recorded separately. No general benchmark or
upstream correctness suite is required.

Check existing Cuprum issues[^11] including the findings from #453. Link a
matching issue or raise a focused upstream issue for each confirmed new finding
with version, platform, sanitized reproduction, expected and actual behaviour
and impact. Record the URL here. If filing requires owner access, give the
owner the prepared issue and ask for its URL. Keep blocked work open until a
supported solution passes the affected Lading scenario. Escalate any required
pin change separately. Never accept a silent fallback.

## Milestones and plateaus

Gate phase 1 and each numbered phase 2 group separately. Preserve green commits
as rollback points. Record the rejection of D6 in a new decision record linked
from the design, preserve historical records and document test-only catalogue
ownership and reuse in the developers' guide. Update stale roadmap language
after approval. Check 5.3.2 only after its capture criteria pass, including
removal of subprocess result and exception types. Track 5.3.3 independently.
Require a final inventory with zero direct calls across both phases and all
gates green before declaring rollout complete.

## Concrete steps

Run the following gates sequentially after each milestone, including after any
final documentation edit. Use Bash with a fresh log directory for each run. Log
focused commands the same way. Stop on failure.

```bash
logs=$(mktemp -d /tmp/lading-532.XXXXXXXX)
set -o pipefail
for gate in fmt check-fmt typecheck lint test markdownlint nixie
do
    make "$gate" 2>&1 | tee "$logs/$gate.log"
    result=${PIPESTATUS[*]}
    printf '%s %s\n' "$gate" "$result" | tee -a "$logs/status"
    test "$result" = '0 0' || break
done
git diff --check
git status --short
```

## Validation and acceptance

Require all seven logged pairs to read `0 0` and a clean whitespace check.
Inspect the entire diff for unrelated formatter or generated spelling changes.
Formatting covers Python and Markdown. Type checking uses `ty` at Python 3.14.
Lint includes Ruff, docstring coverage, Pylint and project rules, Skylos,
duplication and leak checks. Tests include pytest, doctests and workflow
contracts. Markdown lint includes spelling. Nixie checks Mermaid diagrams. A
skipped, interrupted, stale or uncollected witness is incomplete.

## Idempotence and recovery

Repeat the audit against a changed base before relying on old evidence. If
already resolved, stop and report the superseding change. On failure preserve
logs and leave the item open. Discard only owned hunks after review. Revert a
published change with `git revert` using its recorded hash, rerun the gates and
push normally. Never rewrite history.

## Artefacts and notes

Keep the revision, selected node identifiers, fixture roles, observed exits,
sanitized stream assertions, skips, command statuses and log locations in the
execution record. Never copy credentials or an entire environment. If an
upstream limitation emerges, record a minimal reproduction, affected version,
impact and existing tracking link or new issue URL.

## Interfaces and dependencies

Use the repository's existing Python environment and test tools. No additional
dependency, host service, operator command, registry query, artefact build,
installed consumer qualification or publication is required. A source-tree CLI
run establishes only local behaviour.

## Revision note

The owner rejected D6. This revision replaces the documentation-only proposal
with production adoption followed by tests utilizing external commands.
Residual calls now trigger capability review. Approval was confirmed again on
2026-12-27.

[^1]: [the roadmap](../roadmap.md)

[^2]: [users' guide](../users-guide.md)

[^3]: [PR #453](https://github.com/leynos/lading/pull/453)

[^4]: [issue #450](https://github.com/leynos/lading/issues/450)

[^5]: [its adoption plan](issue-450-adopt-cuprum-v0-2-0-beta3.md)

[^6]: [design §7.6](../lading-design.md)

[^7]: [beta assessment](../cuprum-v0-2-0-beta1-adoption-assessment.md)

[^8]: [developers' guide](../developers-guide.md)

[^9]: [CmdMox guide](../cmd-mox-usage-guide.md)

[^10]: [Cuprum guide](../cuprum-users-guide.md)

[^11]: [Cuprum issues](https://github.com/leynos/cuprum/issues)
