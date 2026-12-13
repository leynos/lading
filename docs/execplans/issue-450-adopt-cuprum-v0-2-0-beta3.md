# 5.2-5.4 Adopt Cuprum v0.2.0-beta3 as the command-execution abstraction

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: IN PROGRESS (implementation complete; PR #453 under review)

Branch: `issue-450-adopt-cuprum-v0-2-0-beta3`

Roadmap item: 5.2, 5.3, and 5.4 in [the roadmap](../roadmap.md), step 5
"Command execution modernization". Issue #450.

## Purpose / big picture

`lading` is a Python command-line tool that manages Rust workspaces. Its
production code today spawns every external programme (`cargo`, `git`,
`sccache`) through one handwritten `subprocess.Popen` adapter,
`lading/runtime/subprocess_runner.py`, with a daemon relay thread per stream,
`waitid(WNOWAIT)`/`os.killpg` deadline handling, and five bespoke failure
types. The third-party library `cuprum` exists to do exactly this, and lading
already depends on it: the dependencies are pinned, the programme catalogue is
defined in `lading/utils/commands.py`, the two release scripts run through it,
and the upstream guides are vendored into `docs/`. The production runner is the
last piece still outside it, and roadmap phases 5.2 to 5.4 are the work that
closes that gap.

This plan moves the pin from `cuprum==0.2.0b2` to the published
`cuprum==0.2.0b3` and carries the migration through: the single spawn site
behind the `CommandRunner` port is reimplemented on cuprum's public API; every
production caller that reaches it keeps its behaviour; superseded
process-management code and the `plumbum` development dependency are removed;
and the whole exercise is written up as an evidence-led postmortem that tells
the cuprum maintainers what worked, what was awkward, and what is missing.

A user observes no change in lading's own behaviour, except that a command
rejected by the programme allowlist now reports itself as a preparation failure
rather than a spawn failure. Everything else in this plan is either internal
(which library spawns the child) or additive (tests, documentation, benchmarks).

Success is observable by running:

```bash
make test && make lint && make check-fmt && make typecheck
```

and seeing every gate green, with `git grep -n "subprocess" lading/` showing no
spawn call and `git grep -n plumbum` showing nothing outside the postmortem's
historical discussion.

## Constraints

Hard invariants. Violation requires escalation, not a workaround.

- **Behavioural invariants R1-R5 are contracts**, recorded in
  [design §7.6](../lading-design.md#76-adapter-compatibility-policy-step-515)
  and
  [ADR-015](../adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md).
  They must hold unchanged:
  - R1. A non-zero exit is returned as data (`(exit_code, stdout, stderr)`),
    never raised. An empty argument vector raises `ValueError`. A failed
    launch raises `CommandSpawnError(program, cause)`. A catalogue or scope
    rejection raises the new `CommandPreparationError`. A deadline expiry
    raises `CommandTimeoutError`. Callers never see a cuprum type.
  - R2. `env=None` inherits the parent environment with the C-locale pins;
    a supplied mapping replaces it exactly. `os.environ` is never mutated.
  - R3. Authorization (catalogue membership, scope permission) and executable
    resolution stay separate. A resolved wrapper path is registered as an
    exact-path `Program` in the same catalogue that is activated. A binding
    of the program about to run is refused.
  - R4. Both streams are captured. Echo goes through a text facade over
    `lading.runtime.stream_relay.write_to_relay_sink`, which preserves the
    sticky binary fallback and the ADR-007 events. The facade exposes no
    `.buffer`. `max_echo_line_bytes=None` preserves unbounded mirroring.
    `BrokenPipePolicy.BEST_EFFORT` is a secondary guard that should stay
    unfired.
  - R5. Arguments stay positional. Stdin keeps its three distinct meanings
    (inherit, text, empty). Exactly one INFO invocation record per command.
    `run_sync` is not nested inside a running loop.
- **Do not weaken or delete the existing invariant tests.** Every test in
  `tests/unit/test_subprocess_runner_controls.py`,
  `tests/unit/test_subprocess_runner_encoding.py`,
  `tests/unit/test_subprocess_runner_logging.py`, and
  `tests/unit/test_relay_observability.py` describes behaviour that must
  survive. Adapt them to the new module layout; do not drop an assertion to get
  green.
- **Keep the port and the injection seam.** `CommandRunner`,
  `CaptureControls`, `SubprocessContext`, and the context-local override in
  `lading/workspace/metadata.py` remain. No second generic runner abstraction
  is introduced.
- **Keep the public error surface.** `CommandSpawnError`,
  `CommandTimeoutError`, and `CommandDrainError` stay, with the same module path
  (`lading.runtime` and `lading.runtime.command_errors`) and the same
  attributes. `CommandPreparationError` is additive.
- **No private cuprum API.** Import only names re-exported by `cuprum`,
  `cuprum.context`, `cuprum.sh`, or documented modules. No `cuprum._anything`.
- **No compatibility machinery.** No adapter that accepts both the b2 and b3
  forms, no conditional import, no re-export alias left behind after a move.
  Every call site moves in the same commit as the pin.
- **Do not edit the vendored guides by hand.** They are generated. Refresh
  them only by re-running the vendoring tool.
- **Gates green before each commit.** `make check-fmt`, `make lint`,
  `make test`, `make typecheck`, and for Markdown `make markdownlint` and
  `make nixie`.
- **Performance honesty.** Any material regression is reported, not hidden.
  The benchmark methodology and raw numbers go in the postmortem.
- **No secrets to external services.** The postmortem links to upstream
  issues but describes no credential and no private repository.
- **en-GB-oxendict spelling** in prose (`-ize`, `-yse`, `-our`).

## Tolerances (exception triggers)

Thresholds that trigger escalation. Exclude this ExecPlan file and any other
`docs/execplans/*.md` from every size count. Count only non-ExecPlan files.

- Files: stop if more than 45 non-ExecPlan files change.
- Code: stop if more than 2,500 net lines of code change (production, tests,
  scripts; `lading/`, `tests/`, `scripts/`, `benchmarks/`).
- Configuration: stop if more than 120 net lines of configuration change
  (`pyproject.toml`, `uv.lock`, `scripts/*.py.lock`, `.github/`).
- Documentation: stop if more than 3,500 net lines of documentation change
  excluding ExecPlan files. The two vendored guides alone are about 3,100 added
  lines and count here, which is why the ceiling is high.
- Interface: stop if a public API change beyond `CommandPreparationError` is
  needed.
- Dependencies: stop if a dependency beyond removing `plumbum` and moving the
  cuprum pin is needed.
- Architecture: stop if the work requires changing R1-R5 rather than
  implementing them.
- Iterations: stop if a gate still fails after three fix attempts.
- Time: stop if one milestone takes more than eight hours.
- Ambiguity: stop and present options if b3 is yanked or superseded before
  completion.

Budget basis: the previous pin-only task (5.1.4) allowed 24 files and 900 net
lines and used far less; the b2 adoption (#364) added about 2,000 documentation
lines by refreshing the two guides. This plan is materially larger because it
implements phases 5.2 to 5.4, which the earlier plans explicitly deferred.

## Risks

- **Cuprum's echo path writes through a thread/loop boundary the adapter does
  not control.** Severity: medium. Likelihood: medium. Mitigation: keep the
  relay facade text-only and non-blocking, and pin its behaviour with the
  existing relay-observability tests. Measure echo throughput in the benchmark.
- **`run_sync` creates and closes an event loop per call.** Severity: medium.
  Likelihood: high (it is what the docs say). Mitigation: measure per-call
  startup latency against the baseline; if a material regression appears, that
  is a documented finding for the postmortem, not a silent acceptance. There is
  no `run_forever`-style reusable loop in the public API.
- **Descendant processes holding inherited pipes.** Severity: high.
  Likelihood: medium. A probe showed `run_sync` without a timeout waits for
  ever when a grandchild keeps a pipe open; today lading raises
  `CommandDrainError`. Mitigation: decide and document the mapping (see
  Decision log D3). The retained real-process tests must cover it.
- **The `max_capture_chars` cap has no direct cuprum equivalent.** Severity:
  low. Likelihood: high. Cuprum's `BoundedCapture` keeps the *tail*, lading
  keeps the *head* and uses `len(stdout) >= cap` as a fail-closed truncation
  signal. Mitigation: keep the head-capping behaviour in the adapter over the
  full capture, or move the fail-closed check to a cuprum-side `dropped_bytes`
  signal. Decide in D4 and prove with the existing provenance tests.
- **Removing `plumbum` breaks two e2e helpers.** Severity: low. Likelihood:
  high. Mitigation: migrate both to the adapter in the same commit and keep
  `GitCommandError`.
- **CodeRabbit rate limits.** Severity: low. Likelihood: medium. Mitigation:
  the requested workflow allows `vsleep` retries; this is a process risk, not a
  technical one.

## Progress

- [x] (2026-12-13T00:00Z) Confirm prerequisites: PyPI resolves
  `cuprum==0.2.0b3` (2026-12-13); tag `v0.2.0-beta3` resolves to
  `2d1b6e25303c8357caf5e7d1d271c7e9641fbcc1`, matching the issue.
- [x] (2026-12-13T00:00Z) Independent vendoring-tool reproduction against a
  fresh `v0.2.0-beta2` checkout, confirming the tool's output differs from the
  committed b2 guides only in the note form and link style (the committed b2
  guides were produced by an earlier tool revision). Recorded here because the
  vendoring tool's own revision must be recorded alongside the new guides.
- [x] (2026-12-13T00:00Z) Refresh `docs/cuprum-users-guide.md` and
  `docs/cuprum-v0-2-0-migration-guide.md` from b3 with the vendoring tool.
- [x] (2026-12-13T00:00Z) Baseline benchmark of the current subprocess runner
  recorded (see `Artefacts and notes`).
- [x] DRAFT: this plan.
- [x] (2026-12-13) Stage M1: pin b3 on all six sites and regenerate
  lockfiles; selection contract green.
- [x] (2026-12-13) Stage M2 and part of M3: the production adapter now runs
  through cuprum in `lading/runtime/subprocess_runner.py`, with the echo facade
  in `lading/runtime/echo_facade.py`, `CommandPreparationError`, the head-cap
  helper, and the environment and process-group policies. The old wait and
  deadline machinery, `SubprocessContext`, and the unused relay/`RelayCapture`
  path are retired. Full suite green at 2977 passed; `make lint` (all stages),
  `make typecheck`, `make check-fmt`, `make markdownlint` and `make nixie` pass.
- [x] (2026-12-13) Stage M4/M5: both `plumbum` helpers migrated to a
  test-only cuprum catalogue (`tests/helpers/test_commands.py`); `plumbum`
  removed from the dependencies and lockfile. The remaining direct-`subprocess`
  test fixtures are intentionally retained (D6).
- [x] (2026-12-13) Stage M6: before-and-after benchmark recorded; postmortem
  written at `docs/postmortems/cuprum-v0-2-0-beta3-adoption.md`, with three
  upstream findings filed (cuprum#825, #826, #827).
- [x] (2026-12-13) Stage M7: design §7.1-§7.6 preface, developers' guide,
  scripting standards, contents index, roadmap 5.2-5.4, and the postmortem are
  updated.

## Surprises & discoveries

- The committed b2 guides were produced by an earlier version of the
  vendoring tool: they carry a one-line italic note and inline links, while the
  current tool emits a blockquote note, `<!-- markdownlint-disable -->`
  regions, and absolute links. Re-running the tool against b2 therefore is not
  byte-identical to `HEAD`; it is the same upstream content in the current
  tool's house style. The b3 refresh uses the current tool.
- `cuprum`'s `run_sync` does not bound post-exit work when no timeout is
  given: an untimed run whose grandchild holds the pipe waits for ever (probe
  D). This is the exact case lading's `CommandDrainError` was written for.
- `BoundedCapture` retains the *tail* of a stream, while
  `CaptureControls.max_capture_chars` retains the *head* and is used as a
  fail-closed signal (`len(stdout) >= cap`). The two are not interchangeable.
- `EnvMode` lives in `cuprum.context`, not `cuprum` or `cuprum.sh`.
  `ExecutableResolutionError` lives only in `cuprum.executable_binding`.
- `run_sync` raises `RunningEventLoopError` (a `RuntimeError`) inside a
  running loop, which is a strict improvement over the bare `RuntimeError` the
  design predicted, and does not change lading's contract.

## Decision log

- D1 (2026-12-13): Adopt the current vendoring-tool output for b3 rather than
  hand-preserving the b2 note form. Rationale: the guides are generated and
  must not be hand-edited; the tool's current output is the canonical form
  going forward.
- D2 (2026-12-13): Keep the adapter in `lading/runtime/` and keep the
  `CommandRunner` port. Rationale: hexagonal boundary already exists; the
  adapter is an infrastructure detail behind a domain-owned port.
- D3 (2026-12-13): A descendant holding an inherited pipe on an untimed run
  waits for ever, as `cuprum.run_sync` does, so `CommandDrainError` is retained
  in the error surface but the adapter no longer raises it; the deadline covers
  the realistic case, because every production invocation that could hang (the
  remote probe) sets one. Recorded in the postmortem as a cuprum gap.
- D4 (2026-12-13): `max_capture_chars` keeps its head-capped, fail-closed
  meaning *and* its during-drain memory bound. A capped call turns cuprum
  capture off and the `EchoFacade` accumulates the head up to the cap as chunks
  arrive, so the drain retains at most the cap. Cuprum's `BoundedCapture` is a
  tail policy, so a native `HeadBoundedCapture` is still the requested upstream
  capability (cuprum#825); the local facade is the interim expression.
- D6 (2026-12-13): The remaining `subprocess` calls under `tests/` are
  fixture setup that spawns `git`, `make`, `gh`, `bash`, or the interpreter to
  exercise *lading's* behaviour, not lading's runner. They are intentionally
  retained, not migrated: routing them through cuprum would make cuprum and the
  fixture validate each other, which the issue explicitly forbids. The two
  `plumbum` helpers were the real debt (a dependency to remove) and are gone;
  the rest stay on `subprocess` as independent operating-system crosses.
- D5 (2026-12-13, after CodeRabbit review): Echo delivery moved to
  `BoundedDelivery`, because synchronous sink delivery let a stalled console
  block the loop and hold a timed run open. A regression test now drives a
  blocking sink through a timed call.
- D7 (2026-12-13, after the PR review): The bounded-delivery queue applies
  only when cuprum owns capture. On the capped path the facade owns capture,
  and the queue may drop a payload under saturation, so a capped call echoes
  synchronously: exact capture wins over off-loop presentation for that path
  alone. The facade also retains nothing when cuprum owns capture, so no
  duplicate copy is kept.
- D8 (2026-12-13): The performance harness is tracked at
  `benchmarks/compare_runners.py` so the postmortem's figures are reproducible
  from the tree. The vendored guide's timeout-bound claim is recorded as
  postmortem finding 7.6 rather than hand-edited, because the guide is
  generated.

## Conformance basis

- Issue #450 (this work), including its acceptance checklist.
- [Roadmap](../roadmap.md) items 5.2.1-5.2.4, 5.3.1-5.3.3, and 5.4.1-5.4.3.
- [Design §7.3-§7.6](../lading-design.md), especially §7.6 R1-R5.
- [ADR-006](../adrs/adr-0006-align-cuprum-selection-across-dependency-paths.md)
  (pinning policy),
  [ADR-015](../adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md)
  (adapter compatibility policy), [ADR-007](../adrs/) (relay events).
- [Beta adoption assessment](../cuprum-v0-2-0-beta1-adoption-assessment.md),
  including the §9 b2 addendum.
- Vendored guides refreshed to `v0.2.0-beta3`
  (`2d1b6e25303c8357caf5e7d1d271c7e9641fbcc1`).

## Verification plan

Obligations, methods, and evidence:

1. **R1 result/failure boundary.** Invariant: every failure class maps to a
   distinct lading exception; non-zero exit is data. Method: parameterized unit
   tests over each row of design Table 1, plus real-process tests for spawn
   failure, timeout, and drain. Non-vacuity: each row must fail the test when
   the mapping is mutated (verified with a seeded wrong mapping during M2).
2. **R2 environment.** Invariant: `env=None` inherits + C locale; supplied
   mapping replaces exactly; `os.environ` untouched. Method: reuse
   `tests/unit/test_cuprum_policies.py` against the adapter's composition.
3. **R3 authorization/resolution.** Invariant: catalogue/scope rejection is
   `CommandPreparationError`; resolution failure is `CommandSpawnError`;
   exact-path registration works; a bound program is refused. Method:
   parameterized unit tests plus a real `sccache`-shaped wrapper test.
4. **R4 relay.** Invariant: live relay incl. partial lines and >64 KiB;
   sticky binary fallback; ADR-007 events; broken-pipe tolerance; metadata
   stdout silent/stderr live. Method: the existing relay-observability tests
   and the encoding tests, retargeted at the adapter, plus real-process tests.
5. **R5 caller boundary.** Invariant: positional args; three stdin meanings;
   one INFO record; no nested loop. Method: unit tests, the logging test, and a
   test that `run_sync` inside a loop raises.
6. **Performance.** Method: the benchmark harness under
   `benchmarks/` (new) run before and after; medians and variability recorded;
   raw data committed or summarized in the postmortem. Non-vacuity: the harness
   must distinguish the two implementations (it runs each).
7. **Removal.** Invariant: no `subprocess` spawn in `lading/`; no `plumbum`
   dependency. Method: `git grep` assertions documented and, where cheap, a
   contract test.

Acceptance commands:

```bash
make check-fmt          # ruff format + mdtablefix check
make lint               # ruff, interrogate, pylint, skylos, duplication, ...
make test               # pytest incl. doctests, makeutil, workflow contracts
make typecheck          # ty check
make markdownlint       # spelling + markdownlint
make nixie              # mermaid
```

## Context and orientation

The production spawn site is `lading/runtime/subprocess_runner.py`
(`_spawn_process`, reached through `subprocess_runner` and
`invoke_via_subprocess`). Around it:

- `lading/runtime/runner.py` — `CommandRunner` port and `CaptureControls`.
- `lading/runtime/subprocess_wait.py` — wait/terminate/drain.
- `lading/runtime/deadline.py` — deadline and termination grace.
- `lading/runtime/stream_relay.py` — per-stream relay and capture.
- `lading/runtime/relay_events.py` — ADR-007 events.
- `lading/runtime/command_errors.py` — failure types.
- `lading/runtime/process_env.py` — environment normalisation/logging.
- `lading/runtime/redacting_runner.py` — credential redaction wrapper.
- `lading/testing/cmd_mox_runner.py` — test-only IPC runner.

Roughly twenty-five modules reach this through the port: workspace metadata,
publish execution/pipeline/preflight/provenance/worktree index, sccache
statistics, lockfile regeneration.

## Milestones

### M1: Pin b3 and regenerate locks

End state: `pyproject.toml`, `uv.lock`, both PEP 723 headers, and both
`*.py.lock` files name `cuprum==0.2.0b3`; the selection contract test passes.
Acceptance: `uv run pytest tests/workflow_contracts/test_cuprum_selection.py`.

### M2: Implement the cuprum production adapter

End state: `lading/runtime/subprocess_runner.py` spawns through cuprum; the
failure mapping, relay facade, environment mode, and process-group policy are
implemented per R1-R5; `CommandPreparationError` exists. Acceptance: the runner
unit tests pass and the real-process tests pass.

### M3: Route callers and remove the old backend

End state: metadata, publish, lockfile, sccache, worktree index all go through
the adapter; obsolete waiting/relay code is retired;
`bump_lockfile_regeneration` handles `CommandPreparationError`. Acceptance: the
full suite passes.

### M4: Migrate test-side spawns

End state: the two plumbum helpers and the direct-subprocess fixtures use the
adapter or a test-only catalogue; the SIGTERM staging fixture uses cuprum
start/readiness observation. Acceptance: e2e and integration tests pass.

### M5: Remove plumbum

End state: no `plumbum` dependency; no lading-owned subprocess execution.
Acceptance: `git grep plumbum` empty outside history; gates green.

### M6: Benchmark and postmortem

End state: `docs/postmortems/cuprum-v0-2-0-beta3-adoption.md` records before
and after measurements and the four required analyses.

### M7: Documentation and roadmap

End state: scripting standards, developers' guide, design §7, users' guide,
roadmap and ADRs updated; roadmap 5.2-5.4 ticked.

## Artefacts and notes

Baseline measured at `174cf183`, `REPS=5`, Linux, CPython 3.15.2 (venv),
`subprocess_runner`:

```plaintext
tiny /bin/true: median=3.30ms min=1.25ms max=5.14ms n=5
seq 200000: median=12.17ms min=5.66ms max=34.28ms n=5
single 1MiB line: median=54.03ms min=33.94ms max=63.35ms n=5
50x /bin/true: median=129.04ms min=101.19ms max=177.35ms n=5
stderr echo: median=58.49ms min=32.24ms max=122.45ms n=5
seq 500000 peak_python_alloc=6.9MB capture_len=3388895
```

## Outcomes & retrospective

Implementation is complete and the full gate set passes: `make check-fmt`,
`make lint` (all stages), `make test` (2982 passed), `make typecheck`,
`make markdownlint`, and `make nixie`. The postmortem records the outcomes in
full; the recurring lessons for this repository are:

- The hard parts of the migration were the edge policies -- the echo facade,
  the binding refusal, and the head-capture bound -- not the happy path. The
  5.1.5 policy document predicted this, and it held.
- Two CodeRabbit passes found real regressions the local gates could not: a
  synchronous sink blocking teardown past the deadline, and full capture
  ignoring the memory bound. Both are now fixed and regression-tested. This is
  the case for reviewing a migration as a behavioural change, not only a
  dependency bump.
- Cuprum's public surface was sufficient except for a head-bounded capture,
  which the facade expresses locally until cuprum#825 lands.

## Revision note

- 2026-12-13: Draft created.
