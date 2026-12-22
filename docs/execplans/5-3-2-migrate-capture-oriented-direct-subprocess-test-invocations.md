# 5.3.2 Migrate capture-oriented direct-subprocess test invocations

Status: DRAFT

## Purpose / big picture

A test that launches the uploader must be able to catch a mistake in the
command adapter. Using that same adapter to launch the test subject could hide
the mistake. Preserve the independent child processes selected by decision D6
and resolve the contradictory success criterion in [the roadmap](../roadmap.md).

**Owner decision required.** Reply “Approve 5.3.2 as D6 retention and replace
the migration and type-removal criterion with independent fixture evidence.”
That authorizes the audit and documentation work below. No implementation,
checkbox change or owner-run host command is needed to review this draft. If
migration or removal of fixture-local Python types is still required, leave the
item open and request a replacement design that explicitly revisits D6.

## Constraints

Keep operating-system observations outside the production `CommandRunner` port.
Fixture-local `subprocess` results and exceptions may remain under the proposed
criterion. They must never become part of a Lading domain interface. Preserve
existing checked setup failures and inspectable non-zero CLI exits. Do not add
a wrapper, catalogue, dependency, compatibility shim or shared helper.

Exclude production changes, other fixture migrations, process lifecycle tests,
the Cargo shim's `os.execvp`, dependency internals, pin or lock changes and
release operations. Preserve the existing versioned adapter contract. No change
to the user interface or [users' guide](../users-guide.md) is expected.

## Tolerances (exception triggers)

Allow zero code files and lines, zero configuration files and lines, and at
most three documentation files with 80 net added lines in total, excluding
ExecPlans from both counts. This covers the roadmap and, only if missing, a
short design cross-reference and a developer convention. Stop before exceeding
these limits or changing policy beyond the approved disposition. Record the
evidence, options and trade-offs here and await the owner's direction.

## Risks

A passing suite can conceal a skipped test or an unused helper. Require
collected consumers and executed case identifiers for every row below. A
missing executable, changed role, unexplained result type crossing the port,
missing negative control or contradictory decision blocks closure. Report the
gap separately. Never silently broaden this documentation change.

## Progress

- [x] 2026-12-22 17:43 UTC. Confirmed the branch base and selected 5.3.2.
- [x] 2026-12-22 17:45 UTC. Compared the adoption record with the task and
  incorporated architecture and test review.
- [ ] Obtain explicit owner approval.
- [ ] EP-M1. Record independent observations for all six paths.
- [ ] EP-M2. Reconcile live guidance and validate the accepted disposition.

## Surprises & discoveries

The phase introduction describes a beta2 production migration still to come.
[Merged PR #453](https://github.com/leynos/lading/pull/453) records beta3
adoption, removal of Plumbum and retention of direct fixtures. The historical
beta1 wheel smoke and beta2 policy probes establish different facts. Neither
qualifies a beta3 wheel, another platform or a final 0.2.0 release.

## Decision log

- 2026-12-22. Propose superseding the literal migration and blanket ban on
  subprocess types. Retaining a real child while hiding its result behind a new
  type would add an interface without improving independence.
- 2026-12-22. Expert review separated the adapter check from the child
  observations and required consumer-level evidence for indirect helpers. The
  owner alone can accept the revised criterion.

## Outcomes & retrospective

Planning only. Approval, execution evidence and roadmap closure remain pending.
Record any discrepancy here before claiming completion.

## Context and orientation

At `63703cef1bedc4bc7b511419e6044025222f2626`, 5.2.1 is checked. The production
runner already uses Cuprum behind its port. The two Plumbum helpers moved in
5.3.1. Leave both tasks closed. The separate 5.3.3 `Popen` and SIGTERM staging
exception remains open. The six paths below define the requested review, not a
count of all subprocess imports. The adoption involved a much wider change. No
comparable history of budget increases for this narrow documentation task has
been established.

## Conformance basis

Read [issue #450](https://github.com/leynos/lading/issues/450) with
[its adoption plan](issue-450-adopt-cuprum-v0-2-0-beta3.md) and
[design §7.6](../lading-design.md) for D6 and the runner contract. The
[beta assessment](../cuprum-v0-2-0-beta1-adoption-assessment.md) §§2, 4 and 7
supply historical checks. Keep §6.7 extensions separate. Use the
[developers' guide](../developers-guide.md) for local conventions,
[CmdMox guide](../cmd-mox-usage-guide.md) for isolation and
[Cuprum guide](../cuprum-users-guide.md) for the adopted adapter. Preserve the
recorded `0.2.0b3` selection across dependency paths.

Use `execplans` to maintain this record, `codegraph-mcp` to trace consumers,
`hexagonal-architecture` to distinguish port from fixture, and `python-router`
to select executable evidence. Use `firecrawl-mcp` only for unresolved external
facts. The decision turns on local policy.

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
matching arguments and decoded output without a live external service. Keep
this distinct from the real child processes below.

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
  `DOCSTRING_*` settings. Inspect `_make_docstrings` with `check=False` and the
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

### EP-M1. Establish the baseline after approval

From the repository root record `git rev-parse HEAD` and `git status --short`.
Use CodeGraph to match each launch to its caller, executable, arguments,
working directory, environment, streams and failure handling. Compare with D6.
Run the focused commands above and the gates below. Keep the results in this
plan. Stop if any launch now performs production work.

### EP-M2. Reconcile the decision

Only after EP-M1 succeeds, replace the stale 5.3.2 action and success text with
the approved retention criterion. Explain the exception in the immediate phase
summary where it still promises removal. Preserve unrelated statuses,
historical measurements, completed plans and accepted architectural decision
records. Record the rationale in the design's command execution section if
absent and link it from the developers' guide where fixture practice needs
clarification. A substantive reversal needs a separately approved decision
record and a design reference. No new reuse policy is needed.

## Milestones and plateaus

EP-M1 produces an evidence record and no executable change. EP-M2 produces one
reviewable documentation change. Mark 5.3.2 complete as retained only once the
accepted evidence is complete. Validate the final checkbox diff too. Never
describe that outcome as a completed conversion.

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
published documentation commit with `git revert` using its recorded hash, rerun
the gates and push normally. Never rewrite history.

## Artefacts and notes

Keep the revision, selected node identifiers, fixture roles, observed exits,
sanitized stream assertions, skips, command statuses and log locations in the
execution record. Never copy credentials or an entire environment. If an
upstream limitation emerges, record a minimal reproduction, affected version,
impact and existing tracking link or request separate issue authority.

## Interfaces and dependencies

Use the repository's existing Python environment and test tools. No additional
dependency, host service, operator command, registry query, artefact build,
installed consumer qualification or publication is required. A source-tree CLI
run establishes only local behaviour.

## Revision note

The first draft replaces the proposed mechanical migration with an owner
decision and an evidence requirement because the adoption retained these
fixtures. Both milestones await approval.
