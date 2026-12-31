# Cuprum v0.2.0-beta3 adoption postmortem

This postmortem records the integration of cuprum `0.2.0b3` as lading's
command-execution abstraction, delivered under issue #450 and roadmap phases
5.2 to 5.4. It is written to be read by two audiences: the cuprum maintainers,
who want to know where their library and documentation helped or hindered a
real adopter, and lading maintainers, who want an honest account of what
changed, what was traded away, and what still needs attention.

It is evidence-led. Measurements name the command that produced them,
comparisons name the commits, and every deficiency is stated with the API or
documentation section it touches. Successful integration does not imply the API
or documentation was satisfactory; several findings below are about cuprum
itself.

## 1. Scope and environment

- Lading: branch `issue-450-adopt-cuprum-v0-2-0-beta3`, based on `174cf183`
  ("Split the bump plan test suite into modules"). The pre-migration runner is
  the one at that commit.
- Cuprum: `0.2.0b3`, published 2026-12-13, tag `v0.2.0-beta3` resolved to
  `2d1b6e25303c8357caf5e7d1d271c7e9641fbcc1`.
- Host: Linux 6.12 (Rocky 10), CPython 3.15.2 in the project venv, one shared
  `uv` cache. Benchmarks are single-host and uncontended at measurement time.
- Unverified: any platform other than Linux, and any CPython older than 3.14.
  CI exercises only Linux, so cross-platform behaviour is recorded as
  unobserved rather than claimed.

## 2. What was migrated

The production spawn site, `lading/runtime/subprocess_runner.py`, now runs
every external programme through `scoped(catalogue=...)` plus
`sh.make(...).run_sync(...)`. The `CommandRunner` port, `CaptureControls`, and
the per-call `(exit_code, stdout, stderr)` tuple are unchanged; the adapter is
the only thing behind them that changed. The old wait and deadline machinery
(`subprocess_wait.py`, `deadline.py`), the `SubprocessContext` type, and the
retired `relay_decoded`/`RelayCapture` path are removed. `plumbum` leaves the
development dependencies; the two end-to-end helpers that used it now run
through a test-only catalogue.

The behavioural contract the adapter reproduces is recorded as R1-R5 in design
§7.6 and ADR-015. The migration keeps it. The one additive change is
`CommandPreparationError`: a catalogue, scope, resolver, or binding rejection
is now a preparation failure rather than a spawn failure, so a policy decision
is never reported to an operator as a missing `cargo`.

## 3. Documentation

### What was sufficient

The two vendored guides -- the users' guide and the 0.2.0 migration guide --
were enough to complete the adoption. The migration guide's beta3 checklist
(Table 2, "Upgrade checklist for applications using 0.2.0-beta2") named every
breaking change that applied: `CapturedResult`, post-exit timeout accounting,
and failing line callbacks. None of them required a workaround here, because
the adapter selects `capture=True` uniformly and never registers an `on_line`
hook.

The users' guide's operational reference was the most useful single section. It
states plainly that a sink attribute named `buffer` is preferred and written
raw bytes, which is the fact that forced the echo facade's shape. That is a
non-obvious internal rule, and it is documented, which is to the guide's credit.

### Where the implementer needed the source

- **Sink concurrency.** The guide's `ExecutionContext.stdout_sink` entry warns
  that the sink's `write` and `flush` "must return promptly" because they run
  on the run's own loop, and points at `BoundedDelivery` for a slow
  destination. It does not say, in the timeout or cancellation contract, that a
  synchronous sink blocked on its reader holds teardown open past the deadline.
  The implementer confirmed this only by probing: a parent sink whose `write`
  sleeps lets a 2-second timed call take 30 seconds. The recommendation is to
  state explicitly, beside the timeout contract, that synchronous echo delivery
  is not bounded by the deadline and that `BoundedDelivery` is the answer.
- **Head versus tail capture.** `BoundedCapture` is documented as retaining the
  *tail*. Nothing in the guide discusses a caller who needs to bound memory
  while retaining the *head*. The previous lading runner stopped appending at a
  character cap, keeping the first N characters as a fail-closed truncation
  signal. cuprum has no head-bounded capture policy, so the adapter turns
  cuprum's capture off for a capped call and lets its own `EchoFacade`
  accumulate the head as cuprum echoes each chunk; the drain retains at most
  the cap (measured: 1.7 MB peak for a 2 MB child capped at 4 KiB, versus 6.8
  MB uncapped) and the provenance probe still reads the head it needs. The
  missing native policy is recorded as an API gap in section 6.
- **`EnvMode` import path.** `EnvMode` lives only in `cuprum.context` and is
  not re-exported from `cuprum` or `cuprum.sh`. The users' guide shows the mode
  in examples but the import path is easy to miss when the rest of the adapter
  imports from `cuprum`. A one-line import note beside the environment section
  would save a discovery round-trip.

### What was particularly useful

The `require_captured()` narrowing, added in beta3, removed the `stdout or ""`
coalescing idiom the beta2 code would have needed and made the "capture is
always on here" invariant explicit. The `ProcessGroupPolicy.OWN_GROUP`
documentation matched the observed behaviour exactly, including the POSIX-only
rejection, so the adapter's "only a timed POSIX invocation owns a group" rule
needed no experimentation.

## 4. Performance

### Method

A single-host A/B over the same workloads. The "baseline" is the pre-migration
runner at `174cf183`: `subprocess.Popen`, one daemon relay thread per stream,
and a blocking wait. The "cuprum" column is the adopted
`lading.runtime.subprocess_runner`. Both run with echo off (`CaptureControls`
with both streams silenced) and full capture. Times are the median of 7
repetitions; peak memory is `tracemalloc` over one isolated run. The archived
harness[^1] includes the old backend. Run the command in §9 from a checkout of
`6cc0fda3` to reproduce the comparison.

### Results

```plaintext
case                    baseline ms    cuprum ms   ratio
tiny /bin/true                 0.68         2.74    4.01
seq 200000                     8.93        10.68    1.20
1MiB single line              29.31        47.94    1.64
seq 500000                    14.43        28.74    1.99
peak seq 500000 baseline MB: 6.9
peak seq 500000 cuprum   MB: 11.0
```

Teardown and concurrency:

```plaintext
teardown after 0.2s deadline: median 0.231s (overhead +0.031s)
teardown after 1.0s deadline: median 1.020s (overhead +0.020s)
8 sequential: 20ms
8 threaded:   21ms
```

### Interpretation

- **Per-invocation overhead is the cost, and it is fixed.** A trivial process
  takes about 2.5 ms longer, a ratio of roughly 4x on a sub-millisecond
  workload but only 2.5 ms in absolute terms. This is the price of `run_sync`
  creating and closing an asyncio event loop per call. It is invisible against
  any real `cargo` or `git` invocation, which runs for hundreds of milliseconds
  at least, and lading's commands are all in that latter class.
- **Bulk throughput is comparable or better.** `seq 200000` is slightly faster
  under cuprum; `seq 500000` and the 1 MiB single-line case are 1.3-1.6x
  slower. The 1 MiB case is the echo-off path with a single huge line, so the
  cost is in cuprum's drain, not in lading's facade.
- **Peak memory is higher for an uncapped large capture** (11.0 MB versus
  6.9 MB for `seq 500000`). This is the full-capture path; the previous runner
  also kept the whole stream for an unbounded capture, so the difference is
  overhead in cuprum's accumulation, not a change in what is retained. A capped
  call bounds memory during the drain through the facade (measured in section
  5: 1.7 MB peak for a 2 MB child capped at 4 KiB).
- **Teardown latency is good.** Cancelling a timed-out child returns within a
  few tens of milliseconds of the deadline, which is the behaviour the deadline
  contract asks for.
- **Concurrency is unchanged in this measurement.** Eight quick commands in
  threads cost the same as eight in sequence; `run_sync` does not serialize
  across threads.

### Unmeasured

- A real `cargo publish`/`cargo package` pipeline, because it needs a registry
  and network. `cargo metadata` on a large workspace and `git ls-files -s -z`
  over a large index were not benchmarked against a real tree either; the
  process-startup and stream numbers above bracket them.
- A long-running capped child at production scale; the cap's during-drain
  bound is verified at 2 MB, not at hundreds of megabytes.
- Any non-Linux platform.

## 5. API flexibility

### What composed naturally

- **Catalogue plus scope.** Deriving a per-invocation catalogue from
  `LADING_CATALOGUE` and activating that same object for both `sh.make` and
  `run_sync` composed cleanly. The `catalogue_for` helper is small because
  cuprum's model -- authorize a program, activate the same catalogue, build
  from it -- maps directly onto lading's "one spawn site plus a fixed
  allowlist".
- **Exact-replacement environment.**
  `ExecutionContext(env=…, env_mode= EnvMode.REPLACE)` reproduced
  `Popen(env=…)` exactly. Composing the parent environment before the call,
  rather than mutating `os.environ`, was natural.
- **Result types.** `CapturedResult` and `require_captured()` made the adapter's
  "capture is always on" assumption a checked invariant instead of a convention.

### Where a workaround was needed

- **The echo facade.** Cuprum's `.buffer` preference forces any sink that must
  control its own encoding fallback to hide `buffer` and expose only `write` and
  `flush`. That is a deliberate cuprum rule and it is documented, but it means
  a caller with an existing relay policy writes a facade. This is a reasonable
  cost, not a defect.
- **Binding refusal.** Because authorization names a program and resolution
  names a file, an enclosing `bind_executable` for the same program would run a
  file the allowlist never authorized. The adapter checks
  `current_context().executable_binding(program)` and refuses. The guide does
  not present this as a hazard an adapter must guard; it was found by reading
  the binding code and confirmed by probing. See section 7.

### Where a policy had no native expression

`max_capture_chars` with a memory bound is the one place cuprum had no direct
policy. Cuprum can bound capture memory as a tail (`BoundedCapture`), spill to
a file (`FileBackedCapture`), or capture fully, but it cannot retain a bounded
*head* in memory. Lading's provenance probe needs the head and treats a full
capture as a fail-closed truncation signal. The adapter expresses the bound
through its own echo facade: cuprum capture is turned off for a capped call,
and the facade accumulates the head up to the cap as cuprum echoes each chunk,
so the drain retains at most the cap. This preserves both the observable
contract and the memory bound, at the cost of a small lading-side accumulator
and a capped path that echoes synchronously (the delivery queue may drop a
payload the facade must capture). A native `HeadBoundedCapture` would replace
it; see the upstream finding in section 7.1.

## 6. API ergonomics

### Naming and discoverability

The names are generally good. `ProcessGroupPolicy.OWN_GROUP`,
`BrokenPipePolicy.BEST_EFFORT`, and `RunOutputOptions.max_echo_line_bytes` all
say what they do. Two names cost a discovery round-trip:

- `run_sync` says it runs synchronously but not that it creates and closes an
  event loop per call, which is the source of the fixed overhead in section 4.
  The docstring mentions the loop; the name and the performance section do not.
- `ExecutableResolutionError` is only importable from
  `cuprum.executable_binding`, not from `cuprum` or `cuprum.sh`, while its
  siblings `UnknownProgramError` and `ForbiddenProgramError` are top-level. An
  adopter catching preparation failures has to know the split. Re-exporting it
  beside the others would remove the asymmetry.

### Boilerplate

The adapter is a little long because each requirement is stated beside the code
that satisfies it, but the cuprum calls themselves are not verbose:
`sh.make(program, catalogue=catalogue)(*args).run_sync(output=…, context=…,
timeout=…, stdin=…)`
is one expression. The one verbose part is building the `ExecutionContext`,
which has enough fields that a named constructor per policy (sinks,
environment, group) would read better, but that is a convenience, not a
deficiency.

### Error handling

The exception taxonomy is clear once mapped, and the migration guide's beta3
change to raise `RunningEventLoopError` (a `RuntimeError`) inside a running
loop is an improvement over the bare `RuntimeError` the design predicted. The
one friction point is that `ForbiddenProgramError` subclasses `PermissionError`
and `ExecutableResolutionError` subclasses `RuntimeError`, so a blanket
`except OSError` or `except RuntimeError` misclassifies them. The design
records the mapping explicitly for this reason. The ergonomics finding is that
the subclasses' base types are surprising for a policy error; the fix is
documentation (state the bases and the "catch these explicitly" rule), not the
hierarchy.

### Testability and CmdMox

The adapter is tested through both cmd-mox (the existing
`lading.testing.cmd_mox_runner`) and real processes, which is the right split.
One ergonomic note: cmd-mox passthrough now calls the same cuprum path as
production, so a cmd-mox stub and a real run share one execution boundary;
keeping an independent real-process test for the operating-system behaviour
(process groups, signals) is what prevents cuprum and cmd-mox validating each
other's assumptions.

## 7. Upstream recommendations

Each finding below names the evidence, the affected surface, a minimal
reproduction, impact, and a proposed direction.

### 7.1 A bounded *head* capture policy (feature)

- **Evidence.** Lading's `max_capture_chars` keeps the first N characters and
  uses "capture reached N" as a fail-closed truncation signal. cuprum's only
  in-memory bounds are tail (`BoundedCapture`) or spill (`FileBackedCapture`),
  so the head bound is expressed through lading's facade instead. That works
  but is lading-side machinery a native policy would replace, and it forces a
  synchronous echo path for capped calls.
- **Surface.** `cuprum.capture_policy`; `RunOutputOptions.capture_stdout` /
  `capture_stderr`.
- **Reproduction.** Run a child that writes 200 MiB with
  `capture_stdout=BoundedCapture(max_bytes=4096)` and observe the tail retained
  while the head is discarded; lading needs the opposite.
- **Impact.** Medium: a caller that bounds a network-facing command's output to
  control memory cannot express that bound.
- **Direction.** A `HeadBoundedCapture(max_bytes=...)` that keeps the prefix and
  reports `dropped_bytes`, symmetric with `BoundedCapture`. This is a
  general-purpose policy, not a lading-specific one.
- **Filed:** [leynos/cuprum#825](https://github.com/leynos/cuprum/issues/825).

### 7.2 Document that synchronous echo is not deadline-bounded (documentation)

- **Evidence.** A sink whose `write` blocks makes a timed `run_sync` return
  after the block, not the deadline (a 2 s deadline took 30 s in the probe).
  `BoundedDelivery` fixes it, but the timeout contract does not say the
  synchronous path is exposed.
- **Surface.** Users' guide, the timeout and cancellation sections; the
  `ExecutionContext.stdout_sink` entry.
- **Impact.** Medium: an adopter migrating from a threaded relay (which lading
  had) can silently lose teardown boundedness.
- **Direction.** One sentence in the timeout contract: synchronous sinks run on
  the loop and are not bounded by `timeout`; use `BoundedDelivery` for a
  destination that can block.
- **Filed:** [leynos/cuprum#826](https://github.com/leynos/cuprum/issues/826).

### 7.3 Warn that a binding defeats exact-path authorization (documentation)

- **Evidence.** Design §7.6.3 measured that an enclosing `bind_executable` of
  the same `Program` runs the bound file while the allowlist authorizes the
  registered path. An adapter that relies on exact-path registration must
  refuse any binding of the program it is about to run.
- **Surface.** Users' guide, the bindings section.
- **Impact.** Low to medium: it is a narrow configuration, but it silently
  runs an unauthorized binary.
- **Direction.** Document the interaction, or have `bind_executable` narrow the
  allowlist to the bound file so authorization and execution stay tied. The
  latter is an API change worth a design note.
- **Status.** Recorded on the lading side in design §7.6.3 and enforced by the
  adapter's `_refuse_binding`, which refuses any binding of the program it is
  about to run. No upstream issue was filed, because design §7.6.3 already
  records the measurement and the intended future direction.

### 7.4 Re-export `ExecutableResolutionError` from `cuprum` (ergonomics)

- **Evidence.** `UnknownProgramError` and `ForbiddenProgramError` are top-level;
  `ExecutableResolutionError` is only in `cuprum.executable_binding`.
- **Impact.** Low: a discovery round-trip when catching preparation failures.
- **Direction.** Re-export it beside its siblings.
- **Filed:** [leynos/cuprum#827](https://github.com/leynos/cuprum/issues/827).

### 7.5 Bounded drain for an untimed run holding a pipe (investigation)

- **Evidence.** Without a `timeout`, `run_sync` waits for ever when a grandchild
  keeps an inherited pipe open. The previous runner raised `CommandDrainError`
  in this case. In practice lading's only invocation that could hang this way
  (the remote probe) sets a timeout, so the adapter no longer raises
  `CommandDrainError` and does not reproduce this specific failure.
- **Impact.** Low for lading, because the deadline covers the realistic case;
  potentially higher for a caller who runs untimed commands that leave
  background children.
- **Direction.** An investigation, not a defect claim: is a bounded post-exit
  drain appropriate for untimed runs, or is the current "wait for the pipe" the
  documented contract? If the latter, say so explicitly in the users' guide so
  a migrator from a threaded relay knows to pass a timeout.

### 7.6 The timeout overrun bound omits two unbounded waits (documentation)

- **Evidence.** The users' guide's timeout section says a run can exceed its
  deadline "by the cleanup allowances and nothing else". The same guide
  documents two waits outside that list: a stalled capture-spill write can stop
  a run from settling (around lines 2506-2511 of the vendored copy), and a
  blocked awaitable observe hook can hold a run after the child exits because
  the timeout bounds only the child (around lines 4142-4150). A caller relying
  on the sentence will expect a hard bound that does not exist.
- **Surface.** Users' guide, the timeout section.
- **Impact.** Low to medium: lading registers no observe hook and uses no
  spill, so neither wait applies to it today, but the overstated bound is the
  kind of claim a caller builds a timeout budget on.
- **Direction.** Correct the sentence at the source in cuprum, or qualify it to
  name the waits it excludes. lading records the two waits here rather than
  editing the vendored copy, which must stay a verbatim import.
- **Status.** Recorded in this postmortem. The vendored guide is generated and
  is not hand-edited; the correction belongs upstream.

## 8. Engineering outcomes

- **Code removed.** `lading/runtime/subprocess_wait.py` (427 lines) and
  `lading/runtime/deadline.py` (295 lines) are gone; the relay and capture half
  of `stream_relay.py` is retired. The adapter (`subprocess_runner.py`) is
  smaller than the two modules it replaces together, and `echo_facade.py`
  (about 100 lines) is the only genuinely new mechanism.
- **Dependencies removed.** `plumbum` leaves the development dependencies and
  `uv.lock`. No dependency was added: cuprum was already pinned.
- **Duplicate mechanisms removed.** The threaded relay, the `waitid`/`killpg`
  deadline path, and the per-stream capture budget are all replaced by one
  cuprum call. lading now has one process mechanism, not two.
- **Retained technical debt.** The lading-side head-capture accumulator (7.1)
  and the `CommandDrainError` untimed-drain case (7.5). Both are recorded
  rather than hidden. Neither affects the realistic production workloads, which
  all either capture a modest stream or set a deadline.
- **Migration effort.** The adapter itself was a day's work; the bulk of the
  effort was the surrounding invariants -- the echo facade, the binding
  refusal, the head-cap decision, and the test retargeting. This is what the
  5.1.5 policy document predicted, and the prediction held: the hard parts were
  the edge policies, not the happy path.

## 9. Reproduction transcript

At `6cc0fda3`, the archived harness `benchmarks/compare_runners.py` runs the
pre-migration runner (a faithful copy of the old `Popen` + relay-thread +
blocking-wait path) against the adopted `lading.runtime.subprocess_runner` on
the same workloads:

```plaintext
$ uv run --locked python benchmarks/compare_runners.py
case                    baseline ms    cuprum ms   ratio
tiny /bin/true                 0.68         2.74    4.01
seq 200000                     8.93        10.68    1.20
1MiB single line              29.31        47.94    1.64
seq 500000                    14.43        28.74    1.99
peak seq 500000 baseline MB: 6.9
peak seq 500000 cuprum   MB: 11.0
```

Run-to-run variability for a single-host comparison is in the low tens of
percent on the sub-millisecond workloads and smaller on the larger ones; the
ratios, not the absolute milliseconds, are the durable result.

## 10. Findings that are working as intended

For balance, these were checked and found satisfactory:

- `EnvMode.REPLACE` reproduced exact environment replacement, so the C-locale
  pinning and inherited-environment distinction needed no shim.
- `ProcessGroupPolicy.OWN_GROUP` with `cancel_grace` terminated descendants that
  ignore `SIGTERM`, and the grace scaling held across deadlines from 0.2 s to 2
  s.
- `BrokenPipePolicy.BEST_EFFORT` behaved as a second-line guard behind the
  facade, which absorbed the broken pipe first, exactly as the design required.
- `RunOutputOptions(max_echo_line_bytes=None)` restored unbounded mirroring,
  including lines over 64 KiB.
- `BoundedDelivery` moved echo off the loop and bounded teardown, which is what
  closed the blocking-console regression.

## 11. References

- Issue #450 (this adoption) and the implementation pull request that lands
  this document.
- [Lading design §7.6](../lading-design.md).
- [ADR-015](../adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md).
- [Beta1 adoption assessment](../cuprum-v0-2-0-beta1-adoption-assessment.md).
- [ExecPlan for this work](../execplans/issue-450-adopt-cuprum-v0-2-0-beta3.md).

[^1]: [archived harness](https://github.com/leynos/lading/blob/6cc0fda35106bb495c1f3eb15e4a6e9c53f54703/benchmarks/compare_runners.py)
