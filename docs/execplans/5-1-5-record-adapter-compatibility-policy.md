# Record the adapter compatibility policy (5.1.5)

Status: COMPLETE — M1 and M2 done; 5.2 out of scope.

This ExecPlan is a living document. Keep Constraints, Tolerances, Risks,
Progress, Surprises & discoveries, Decision log, Outcomes & retrospective,
Conformance basis, and Verification plan current at each milestone.

## Purpose / big picture

Record a sufficiently precise policy for one cuprum execution adapter behind
`CommandRunner`, targeting **cuprum v0.2.0-beta2 (`0.2.0b2`)**. A maintainer
must be able to implement the later execution migration without guessing how
results, failures, environments, executable authorization, or relay behave.
Success for 5.1.5 is a coherent design §7, a substantive architectural decision
record (ADR), and maintainer guidance. It is not an implemented adapter or a
certified release artefact. This pull request delivers that documentation --
design §7.6, ADR-015, the assessment addendum, the maintainer guidance and the
roadmap entry -- and not the adapter itself, which is 5.2.

## Constraints

Preserve the existing callable signature and `(exit_code, stdout, stderr)`
result, non-zero exits as data, and domain exception translations. Keep cuprum
objects inside the adapter; callers continue to depend on the runner port.
Preserve positional argument vectors, C-locale normalization, text-first relay,
and cmd-mox isolation. Never implement environment replacement by mutating
process-global `os.environ`, and never retain a subprocess execution fallback.
The existing cmd-mox response-environment protocol is a separate concern; this
prohibition concerns composing child environments, not silently removing that
protocol's existing behaviour.

This implementation is documentation-only. Do not change Python, Rust,
dependency pins, lockfiles, runtime interfaces, tests, or release workflows. Do
not perform the production migration, the six direct-subprocess test
migrations, the two plumbum helper migrations, or release certification.
Dependency-internal subprocess use and the cargo shim's `os.execvp` replacement
remain outside phase 5. Existing upstream tracking in assessment §6.7 remains
the index; no duplicate upstream issues are needed.

## Tolerances (exception triggers)

The expected implementation touches at most seven documentation files: design,
new ADR, developer guide, contents, roadmap, assessment addendum, and this
plan. A user-guide clarification may replace the addendum within that bound or
be recorded as a justified eighth file. Any runtime change, new dependency,
changed public signature, weakened contract, or required second execution
backend is outside tolerance. Record the proposed deviation, affected
requirements, and options here, set status BLOCKED, and obtain direction before
proceeding. There is no elapsed-time limit. Stop on disk exhaustion or
unavailable compiler admission; do not clear caches or alter shared services.
Report failing gates with their logs rather than treating partial validation as
success.

## Risks

The main risk is applying beta1 conclusions to beta2 (high impact, observed).
The tagged beta2 guide documents native environment replacement and best-effort
broken-pipe handling. Revalidate against that exact version before recording
which compatibility machinery is necessary. Repository pins remain beta1 at the
planning baseline; another worktree is adopting beta2 independently.

A second risk is confusing a spawn failure with policy rejection (high impact).
Catalogue rejection must never become a misleading missing-Cargo diagnostic. An
exec shim would also move target failure into a child process, requiring a real
error channel rather than interpreting exit 127 or parsing stderr. Native
replacement avoids that extra failure boundary.

A third risk is overstating validation (medium impact, observed). Existing
roadmap prose calls a release artefact certified, whereas the supplied task
explicitly withholds certification. Preserve historical evidence with dates; do
not extrapolate dependency or stub-uploader smoke tests to migration or
cross-platform certification.

## Progress

- [x] (2026-10-20) Inspected branch ownership and renamed the working branch.
- [x] (2026-10-20) Completed two Wyvern reconnaissance assignments and inspected
  their source evidence in context pack `pk_au7yfut7`.
- [x] (2026-10-20) Researched tagged beta2 documentation using Firecrawl.
- [x] (2026-10-20) Completed six-perspective community-of-experts review;
  reconciled path resolution, exception ownership, gate safety, and memory
  costs.
- [x] (2026-10-20) Passed formatting, typechecking, lint, tests, Markdown
  spelling/lint, and Mermaid validation for the planning documents.
- [x] (2026-11-24) Committed, pushed, and opened draft planning pull request
  [#366](https://github.com/leynos/lading/pull/366).
- [x] (2026-11-24) Obtained approval to execute this plan.
- [x] (2026-11-24) Rebased onto `origin/main` at `0c1ad3f`, which merged
  PR #364 and moved the pin to `cuprum==0.2.0b2`; ADRs moved to `docs/adrs/`.
- [x] (2026-11-24) M1: recorded R1–R5 as design §7.6 and the decision as
  ADR-015, linked from the design and `docs/contents.md`, and reconciled the
  beta1 findings with measured beta2 behaviour in assessment §9.
- [x] (2026-11-24) M2: added the internal adapter policy to the developer
  guide, confirmed no users'-guide change is needed, corrected the roadmap's
  certification wording, marked 5.1.5 done, and passed all seven gates.
- [x] (2026-11-24) Local `coderabbit review --agent` assessment over the
  milestone commit raised two findings; both were verified against source, both
  were valid, and both are fixed in the follow-up commit (see the Decision log).
- [x] (2026-11-29) Hosted completeness assessment driven to a clear verdict over
  nine rounds, then rebased onto `origin/main` at `6768763c` for merge.
- [x] (2026-12-01) Two further rebases for merge, onto `51fa9ecc` and then
  `8c744513`, each found `main` holding the number this branch had taken, so
  this decision moved to ADR-014 and then ADR-015. See the Decision log.

## Surprises & discoveries

The local dependency is `cuprum==0.2.0b1`, despite the requested beta2 target.
The local assessment is a historical beta1/source-level assessment, not a beta2
API specification. The beta2 guide explicitly supports
`ExecutionContext(env=..., env_mode=EnvMode.REPLACE)`, with `EnvMode` imported
from `cuprum.context`. Its default is `EnvMode.OVERLAY`. This removes the
assessment's principal reason for an environment exec shim.

Beta2 also documents `BrokenPipePolicy.BEST_EFFORT`; this alone does not prove
lading's text-first encoding fallback and relay-observability policy. The
existing relay helpers remain the policy reference. The runner protocol calls a
supplied environment “overrides”, but the concrete production runner uses exact
replacement after normalization. Cmd-mox intentionally composes an inherited
environment before real passthrough; these are distinct boundaries.

Measurement at implementation time added five findings the planning evidence
did not contain. A per-call `EnvMode.REPLACE` discards ambient `env(...)`
overlays as well as the parent environment, so the adapter needs no extra
defence against a scope overlay. An absent `PATH` under `REPLACE` falls back to
the platform default search path and still resolves a bare name; an empty
`PATH` also resolves one, but only from the child's `cwd`, because POSIX reads
the empty entry as that directory. The two cases are not equivalent, and
neither is a way to forbid lookup, so the adapter must not synthesize either. A
relative `PATH` entry is anchored to the child's `cwd` when one is given and to
the parent's working directory otherwise, and a relative target follows the
same rule rather than being refused when `cwd` is omitted. `bind_executable()`
preserves logical identity, reports `resolved_path`, and refuses to widen the
allowlist, so the assessment's executable-identity gap is narrower than §6.4
implied -- but it does not authorize the bound file either, which is why
exact-path registration is what the adapter uses. Finally, a text facade that
absorbs `BrokenPipeError` prevents cuprum's `BEST_EFFORT` policy from firing at
all, so the ADR-007 event and a `relay_fallbacks` entry can be kept disjoint.
All of it is recorded in assessment §9.

## Decision log

- (2026-10-20) Plan a documentation-only implementation of 5.1.5. Runtime
  migration remains 5.2 onward, and dependency adoption remains separate.
- (2026-10-20) Prefer beta2 native replacement over an exec shim. Describe the
  shim's conditions and obligations, but do not require one when the target API
  already preserves the contract. This follows the user requirement “where
  necessary” and avoids an unnecessary process/error boundary.
- (2026-10-20) Retain a narrow text sink policy where native options do not
  provide text-first compatibility. The concrete compatibility commitment is
  the task's existing relay contract, not an incremental migration convenience.
- (2026-10-20) Reconcile certification wording during implementation without
  erasing dated 5.1.4 evidence or marking downstream migration complete.
- (2026-11-24) Measure the pinned `cuprum==0.2.0b2` directly rather than
  reasoning from the beta1 assessment or the vendored guides. Four findings
  changed the policy text from what the plan sketched: a per-call
  `EnvMode.REPLACE` discards ambient `env(...)` overlays as well as the parent
  environment; an **absent** `PATH` falls back to the platform default search
  path while an **empty** one does not; `bind_executable()` preserves identity
  without widening authorization, so the executable-identity gap is narrower
  than the assessment implied; and a text facade that absorbs `BrokenPipeError`
  produces no `relay_fallbacks` entry, which fixes the division between the
  ADR-007 event and the cuprum record.
- (2026-11-24) Correct an inverted trust rule that the first review pass did not
  catch and the second did. `bind_executable()` authorizes the logical
  `Program` only; a permitted program bound to an unrelated executable runs
  that executable with no check on it. The earlier draft claimed the opposite
  -- that the file bound is the file authorized -- which would have licensed a
  future binding to skip path authorization. Design §7.6.3, ADR-015, the
  developer guide and assessment §9 all state the measured asymmetry now.
- (2026-11-24) Correct a probe conclusion rather than the code it described. The
  draft said a relative target "failed without a `cwd`"; the probe that
  produced that had simply run from a directory that did not contain the
  target. With positive and negative controls, `./tool` resolves against the
  parent's working directory when `cwd` is omitted, and fails only where the
  file is absent. The lesson is to vary the controlled variable: the earlier
  probe changed the failure it observed without establishing which directory
  the OS had searched.
- (2026-11-24) The hosted completeness assessment found five defects, all
  confirmed by measurement, and the local probe habit above is why four of them
  had survived. Two catalogues cannot be combined by nesting: their allowlists
  intersect, so an exact-path `Program` registered in a separate local
  catalogue is denied while `scoped(catalogue=LADING_CATALOGUE)` is active. The
  policy now requires one per-invocation catalogue derived from
  `LADING_CATALOGUE` that carries the exact paths, activated and built from
  together. `RUSTC_WRAPPER` is not necessarily absolute -- `detect_wrapper`
  accepts a bare or relative name and its tests pin the bare case -- so the
  policy adds a resolution-and-validation step before registration. §7.5 and
  roadmap 5.2.2 still said "do not wrap the sink", contradicting §7.6.4; both
  now require the facade and keep `BEST_EFFORT` as the unfired guard. The
  echo-memory claim attributed capture buffering to echo: with
  `max_echo_line_bytes=None` cuprum builds no limiter and writes chunks
  straight through, so only the capture buffer grows. Finally, the two opt-ins
  are pinned by two modules, `test_cuprum_policies.py` for `EnvMode` and
  `test_cuprum_echo_policies.py` for `BrokenPipePolicy`; the ADR and adjacent
  guidance named only the first.
- (2026-11-24) A second assessment round caught the previous fix over-reaching.
  `Path` normalization does collapse `./sccache` onto the bare name, but a
  value with a separator such as `bin/sccache` keeps it, and the platform then
  resolves it against `cwd`, not `PATH`. Controls in both directions confirmed
  it: the path form failed when only `PATH` held the file and succeeded when
  only `cwd` did, while the bare form showed the mirror image. The policy now
  preserves both routes instead of flattening every non-absolute value onto
  `PATH`. The lesson repeats the earlier one -- the previous probe varied one
  case and generalized from it -- so this time each case has its own negative
  control.
- (2026-11-24) A fourth round found two contract-level defects, both worth
  keeping. The §7.4 sketch discarded `cwd` in its production branch, so a
  caller passing a working directory would silently run elsewhere; it now passes
  `ExecutionContext(cwd=cwd)`, which is also the only correct route, since
  `cwd` is a reserved builder keyword that raises `TypeError` rather than
  serializing. And §7.6.3 had classified an unresolvable wrapper as a
  preparation failure, which would have changed the exception an existing
  caller sees: a missing wrapper is a `CommandSpawnError` today, and the parity
  requirement keeps it one. Only catalogue, scope and resolver failures are
  preparation errors; a missing wrapper is a missing executable.
- (2026-11-25) The final assessment round corrected an empty-`PATH` claim, and
  it is the sharpest instance of the pattern running through this plan's
  reviews. The text said an empty `PATH` makes a bare-name launch fail. It does
  not: POSIX reads the empty entry as the child's working directory, so the
  name resolves from `cwd` and fails only when absent. Re-measured on the
  pinned cuprum, CPython 3.14, in both directions, with a plain `subprocess`
  control agreeing. The earlier probe had used an empty `PATH` with the tool
  absent from `cwd`, which showed a failure for the wrong reason -- the same
  one-sided-probe error as the relative-target and `bind_executable()` cases.
  The design, the assessment addendum, the A3 discharge and the 5.2 test
  specification now all carry the corrected rule and both controls.
- (2026-11-25) A further round caught two flaws in the test specification I
  wrote for that correction, both of which would have produced tests that pass
  for the wrong reason. The empty-`PATH` negative control asserted a raw
  `FileNotFoundError` at the adapter boundary, where §7.6.1 requires
  `CommandSpawnError` with the cause chained; the raw type belongs only to a
  direct cuprum or `subprocess` probe. It also said "when only `PATH` holds the
  file", which is incoherent when `PATH` is empty — the control now puts the
  executable in a directory an empty `PATH` does not search. And the bare-name
  control needed an explicit non-empty `PATH` excluding `cwd`, since an empty
  `PATH` would resolve from `cwd` and make it pass vacuously. Writing the
  assertion and the control together is what surfaced all three.
- (2026-11-25) The formal review found two more, both real. An enclosing
  `bind_executable` of the same `Program` is inherited by the adapter's scope
  and overrides exact-path registration: measured, a registered
  `/tmp/bindtest/legit` with an enclosing binding of that same `Program` ran
  `/usr/bin/echo` and reported it, while the unbound control and a binding of a
  different `Program` both ran the registered file. The policy had claimed the
  registered path is the executed path without qualification. It now states the
  exception and requires the adapter to refuse that configuration, because
  accepting it would execute an unauthorized binary behind a passing
  authorization check. Separately, the roadmap attributed the
  distribution-wheel smoke to `0.2.0b2` when the recorded smoke in the 5.1.4
  plan used `0.2.0b1`; the 5.1.5 measurements do cover `0.2.0b2` but are
  probes, not a wheel smoke. Both are now stated as measured.
- (2026-11-25) The resumed review caught the two documents disagreeing about the
  rule it had just produced: the ADR refused any binding of the program about
  to run, while the design refused only a binding to a different file, so an
  implementer following the design could accept a run the ADR forbids. The
  instruction was to make the design match the accepted ADR, and the stricter
  rule is also the better one: a binding that names the registered path today
  can change without the adapter noticing, so refusing every binding keeps the
  decision with registration instead of making the adapter adjudicate whether
  two sources of truth still agree. Design §7.6.3 and the 5.2 test
  specification now match ADR-015, and the test covers the same-path binding as
  well as the different-file one.
- (2026-11-25) The next round found the rule stated in prose but not in the
  production sketch, which was the one place an implementer would copy from:
  the sketch entered the catalogue scope and ran the command with no binding
  guard, so a reader following it could execute a file the allowlist never
  authorized. It now calls `current_context().executable_binding(program)` and
  refuses when that is not `None`, which is exactly the rule §7.6.3 states.
  Verified the lookup reports an inherited same-program binding and returns
  `None` otherwise. The same round caught two stale self-descriptions in this
  plan: the purpose section still said the PR "supplies the plan only" after it
  had delivered the design, ADR and guidance, and the artefacts note still
  instructed a draft PR with an open roadmap checkbox. Both are corrected, the
  second as recorded history rather than live instruction.
- (2026-11-29, repeated 2026-12-01) Rebasing before merge three times exposed
  an ADR numbering collision, because `main` allocates numbers faster than this
  branch merges. On 2026-11-29 `main` had independently allocated ADR-0012 to
  "Confine every bump write target", so this decision moved to ADR-013. On
  2026-12-01 `main` had allocated ADR-0013 in turn, to "Check live publish
  registry credentials before the pre-flight", so this decision moved to
  ADR-014, and a further advance of `main` to `8c744513` took ADR-0014 as well,
  for "Show documentation rewrite diffs during bump dry runs", so it moved once
  more to **ADR-015**. Its file is now
  `docs/adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md`.
  Each time, every reference was updated — design §7.6, `docs/contents.md`, the
  developer guide, the assessment addendum and this plan — and each rebase
  conflicted in `docs/contents.md` (both branches added an ADR list entry and a
  link definition) and, the first time, in the assessment addendum. All were
  resolved by keeping `main`'s lower-numbered ADR and carrying this decision on
  the next free number. `main`'s own ADRs and their references were left
  untouched.
- (2026-11-29) The re-assessment after the rebase found two more. The A6
  discharge still named ADR-012, missed because the bulk renumber ran before
  that sentence existed in this form; it now names the ADR and explains the
  renumbering. More substantively, §7.6.1 said a preparation error would be
  "recorded as `cargo_exit`", and reading the handler showed that fallback is
  never reached: `_run_workspace_lockfile_update` catches only
  `(CommandSpawnError, ValueError)` and `_attempt_single_lockfile_update`
  catches only `LockfileRegenerationError`, so a preparation error escapes
  both, aborts the remaining manifests, skips the outcome and failure counters
  and loses the aggregated repair list. The per-run duration still records,
  because both entry points observe it in a `finally`. The design now states
  that consequence, and 5.2.1's obligation is to widen the catch and assert
  attempt-all behaviour rather than just add a label.
- (2026-11-29) The first review of the rebased head found two internal
  contradictions, both of which the earlier rounds missed because the claims
  were true of the adapter in isolation and false of the repository. The
  developer guide said "No module outside the adapter imports a cuprum type";
  `scripts/release_gh.py` and the two cuprum policy test modules do, by design.
  The rule is now scoped to `CommandRunner` callers, with the independent
  cuprum uses named so the boundary is explicit. The roadmap's 5.1.5 bullet
  also still said broken-pipe relay "needs no compatibility shim", which its
  own 5.2.2 contradicts by requiring a facade that absorbs `BrokenPipeError`
  and emits the relay events; the bullet now distinguishes the retired
  environment shim from `BEST_EFFORT`'s secondary-guard role.
- (2026-11-29) The follow-up round found the same two claims surviving in
  neighbouring text, which is the predictable cost of fixing a claim where it
  was reported rather than everywhere it appears. The developer guide still
  said "the only cuprum execution in the tree is the release uploader's";
  `scripts/format_markdown.py:_invoke` also calls `run_sync`, and
  `tests/helpers/cuprum_harness.py:run_child` executes children through cuprum,
  so the guide now names all three independent paths and says plainly that none
  routes through `CommandRunner`. Design §7.5 item 2 still read "neither needs
  a shim" and called `BEST_EFFORT` a reproduction of the relay policy; it now
  separates one retirement from one demotion. `docs/contents.md` still
  described the beta2 follow-up as retiring "the environment and broken-pipe
  shims", now corrected to match. A grep sweep for the phrases confirms none
  survives.
- (2026-11-29) The next round found the same class of error in the design's
  scope claims: §7.6's introduction and §7.2 item 1 both called
  `subprocess_runner` `the only production spawn call` / `boundary`, while
  `scripts/release_gh.py:run_gh` calls cuprum's `run_sync` on the release path.
  §7.2 item 6 already said the uploader has its own edge, so the document
  contradicted itself. Both claims are now scoped to the `CommandRunner`
  backend with the release path named as separate, and the same qualification
  is applied to §7.5's `subprocess.Popen` sentence and to ADR-015, which
  carried it too. The lesson stands: a claim about "the only" needs a
  repository-wide check, not a check of the subsystem it describes.
- (2026-11-29) Scoping that claim cost the §7.6 introduction its link to
  ADR-015: the rewrite replaced the sentence that carried it along with the
  overclaim. The review caught that the design then referenced its own ADR
  nowhere, which the ExecPlan requires. The link is restored as its own
  sentence, and every ADR-015 reference in the delivered set was re-checked:
  design §7.6, `docs/contents.md`, the roadmap, the developer guide and the
  assessment addendum each carry exactly one, and this plan carries many
  because it is the delivery record for them.
- (2026-12-01) Rebasing onto `origin/main` at `51fa9ecc` found `main` holding
  ADR-0013 for "Check live publish registry credentials before the pre-flight",
  so this decision moved to ADR-014, and a further `main` advance to `8c744513`
  found ADR-0014 taken too, by "Show documentation rewrite diffs during bump
  dry runs", so it moved again to ADR-015. The restored §7.6 link is the one
  reference the mechanical sweep cannot reach: it was added by a later commit
  than each renumbering, so it replays cleanly and keeps the number it was
  written with. It has needed the manual fix at every renumbering,
  `adr-0013-record-…` then `adr-0014-record-…`, both since renamed to
  `docs/adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md`,
  and is corrected with the rest each time. The conflict surface was the same
  each time too — `docs/contents.md`, where both branches add an ADR list entry
  and a link definition, and this plan's own decision log — plus
  `docs/lading-design.md` §7.6, where the previous scoping rewrite and the
  renumber touched adjacent lines.
- (2026-11-30) The formal review of the rebased head found one tense error worth
  keeping: `docs/contents.md` said the beta2 follow-up "leaves lading's text
  facade in place", which reads as though the facade exists. It does not —
  `lading/runtime/stream_relay.py` provides `write_to_relay_sink`, but the sink
  facade over it is 5.2 work. The entry now says the facade is still to be
  built and that `BEST_EFFORT` is that future facade's guard. The ADR's
  reference line had the same problem ("the facade continues to emit") and now
  says "must keep emitting". A sweep of the remaining facade mentions found
  them all inside future-tense design statements, which is the correct voice
  for a policy record.
- (2026-11-30) That sweep was incomplete: two more instances read as though the
  facade existed. Design §7.5 said `BEST_EFFORT` "does not retire lading's
  relay facade", and assessment §9 said the stateful sink "is the text facade
  design §7.6.4 requires". Both now say the facade is what 5.2 has yet to
  build, so the requirement and the thing required cannot be confused. This is
  the fourth round in which a fix swept its own neighbourhood only after a
  reviewer pointed at it; the lesson recorded earlier applies again, and the
  grep is now the first step rather than the last.
- (2026-12-01) The formal review's one finding was a stale citation, and fixing
  it exposed the same pattern once more. The ADR's reference list named
  assessment §8 and stopped there, in a decision that relies on §9's beta2
  measurements and explicitly supersedes §8's relay-sink and binary-fallback
  conclusions; it now names §9 and says why. Design §7.5 carried the same
  omission -- it listed sections 1, 3, 4 and 7 -- so both were corrected
  together rather than one being left for the next reviewer.
- (2026-11-24) Record `CommandPreparationError` as the one type this policy
  requires without introducing it. Naming it in §7.6.1 and deferring the
  definition to 5.2.1 keeps the plan documentation-only while making the
  spawn-versus-policy distinction implementable. `bump_lockfile_regeneration`
  wraps only `(CommandSpawnError, ValueError)`, so a preparation failure would
  escape both handlers uncaught: remaining manifests would not be attempted,
  the outcome and failure counters would not be recorded, and the operator
  would lose the aggregated repair list. The duration observation is the
  exception -- it runs in a `finally` at both entry points -- so only the
  outcome and failure counters are lost. The design records that obligation for
  the same commit. An earlier draft said the failure would merely be labelled
  `cargo_exit`; the assessment showed that fallback is never reached on this
  path, and the design now states the real consequence.
- (2026-11-24) Keep the relay facade even though beta2 offers native
  `BrokenPipePolicy.BEST_EFFORT`. The two record different things -- a relay
  decision versus an unabsorbed sink failure -- and the facade is what
  preserves the encoding-fallback decision and its event. `BEST_EFFORT` is
  selected as a guard that should not fire.
- (2026-11-24) Record ADR-015 rather than folding the decision into §7.6. The
  plan's tolerance allows a new ADR, and the rejected alternatives (overlay,
  global mutation, exec shim) are the part a later maintainer is most likely to
  re-propose.
- (2026-11-24) Fix two review findings rather than defending them. The first
  was a real gap in this plan, not in the policy: it asserted gate results were
  recorded in `Concrete steps and validation` before they were, and marked
  5.1.5 done while M2 was still open. Both are now recorded. The second was a
  false sentence in design §7.6.2 that contradicted the bullet above it and the
  measurement in assessment §9 -- forwarding `None` under `REPLACE` yields an
  empty environment, not inheritance. It now says what happens and names
  `OVERLAY` as the only mode where `None` inherits.
- (2026-11-24) Correct, rather than repeat, the earlier claim that the planning
  logs remain available. They do not: this run wrote to the same `/tmp` paths.
  The plan now separates the figures observed on 2026-10-20 from the logs that
  exist today.

## Outcomes & retrospective

Planning has established a beta2-specific direction and identified stale beta1
assumptions. No runtime migration, dependency bump, or release validation has
been performed by this plan. The six expert perspectives completed review and
their findings were incorporated. Planning gates passed on 2026-10-20:
`make fmt`, `make check-fmt`, `make typecheck`, `make lint`, `make test`,
`make markdownlint`, and `make nixie`, and tests then reported 1,332 passed and
30 skipped with 106 snapshots passing. Those figures are recorded as observed
on that date; their logs are no longer available, because the implementation
run below reused the same `/tmp/<gate>-lading-5-1-5.out` paths and overwrote
them. The implementation-run outcomes and their current logs are recorded under
`Concrete steps and validation`. Both sets are regression baselines, not beta2
adapter integration evidence.

Implementation on 2026-11-24 rebased onto `origin/main` at `0c1ad3f`, which had
already merged the beta2 adoption (PR #364), moved the pin to
`cuprum==0.2.0b2`, and renamed the ADR directory to `docs/adrs/` with ADR-0010
and ADR-0011 allocated, so the decision was recorded as ADR-012 rather than
010. It was renumbered three times as `main` kept allocating the number this
branch held -- first to ADR-013, then ADR-014, then ADR-015 -- because two ADRs
may not share a number. The rebase changed which facts were available, not the
plan's scope: the design gains §7.6 with R1–R5, ADR-015 records the decision
and its rejected alternatives, assessment §9 reconciles measured beta2
behaviour with the beta1 findings without rewriting them, the developer guide
gains the internal adapter policy, and the roadmap marks 5.1.5 complete with
bounded evidence wording. Documentation only: no Python, Rust, dependency,
lockfile, test, or workflow file changed. Gate outcomes and the A1–A6
discharges for this milestone are recorded under
`Concrete steps and validation`.

**Retrospective.** The plan's central bet — that measuring the pinned beta
directly would beat reasoning from the assessment and the vendored guides — was
right, and it paid three times. Four review findings were factual errors in
this branch's own prose, not in the policy: the `None`-under-`REPLACE`
behaviour, the `bind_executable()` trust rule, relative-target resolution, and
absent-versus-empty `PATH`. Three of those came from probes that changed one
variable without controlling the others, and each was caught only by a later
review pass. The lesson for a future policy task of this shape is to write the
probe with its negative control before writing the sentence the probe supports.

Nothing here certifies the adapter. R1–R5, `CommandPreparationError`, the
exact-path registration and the relay facade are all 5.2 work; this plan
supplies the decisions they need so that work makes none of its own.

The hosted completeness assessment earned its keep. It found five real defects
that three local review passes and seven green gates had not: two catalogues
cannot be unioned by nesting, so the "local catalogue" the policy described
would have been denied; `RUSTC_WRAPPER` is not always absolute; §7.5 and
roadmap 5.2.2 still contradicted §7.6.4 about wrapping the sink; the
echo-memory claim described capture; and the ADR attributed both opt-ins to one
test module. Each was reproduced before being fixed. The pattern is the same as
the four earlier corrections -- a claim written from one observation without
the control that would have falsified it -- and it is the reason the policy
carries measurements rather than reasoning from the assessment.

## Context and orientation

Start with `docs/contents.md`, `docs/repository-layout.md`, and
`docs/documentation-style-guide.md`. The architectural boundary is
`lading/runtime/runner.py:CommandRunner`. The current implementation is
`lading/runtime/subprocess_runner.py`, including `CommandSpawnError`,
`normalize_environment`, and `invoke_via_subprocess`. Locale policy lives in
`lading/utils/process.py`; relay policy lives in
`lading/runtime/stream_relay.py` and `lading/runtime/relay_events.py`.
`lading/utils/commands.py` owns `LADING_CATALOGUE` for cargo, git, and sccache.

`lading/cli.py:_select_runner` selects the production or cmd-mox runner.
`lading/testing/cmd_mox_runner.py` owns inter-process communication (IPC),
cargo namespacing, filtered PATH, PWD, input, and result reporting. Metadata
and publishing callers in `lading/workspace/metadata.py` and
`lading/commands/publish_execution.py` own domain-specific error translation.
The uploader already has a separate process edge in `scripts/release_gh.py`;
this task does not move it.

Read `docs/lading-design.md` §7, the assessment §§3–4, §6.7, and §7,
`docs/cuprum-users-guide.md`, and `docs/cmd-mox-usage-guide.md`. The imported
cuprum guide is beta1-era context; use the tagged beta2 guide below for target
API facts. Read ADR-006 for dependency ownership and ADR-007 for relay events.

Required skills are `execplans`, `codegraph-mcp`, `hexagonal-architecture`, and
`python-router`. Use CodeGraph for semantic relationships and `context_pack`
for agent evidence exchange. Use `firecrawl-mcp` for remote documentation and
`logisphere-experts` for design review. Follow `python-router` to testing or
verification skills only if later runtime work is explicitly authorized. Use
`commit-message` and `pr-creation` for delivery.

## Conformance basis

The repository baseline is commit `16b2c1a7698971bba24adbc8b7377277746121b5`.
There is no separate Terms of Reference for this task. Governing inputs are the
user-supplied roadmap 5.1.5, the checked-in roadmap §5.1, design §7, assessment
§§3–4 and §7, ADR-006, ADR-007, and the documentation style guide at that
revision. Where completion claims conflict, the task's no-certification scope
governs this work.

Use these selective trace identifiers in review notes:

- R1: tuple, non-zero result, and exception parity → M1 policy → A1 review.
- R2: inheritance/replacement, locale, and no global mutation → M1 → A2.
- R3: validated exact executable registration and scope → M1 → A3.
- R4: text-first relay and capture after sink failure → M1 → A4.
- R5: one adapter, cmd-mox isolation, and explicit downstream scope → M1/M2 →
  A5.
- R6: durable design/ADR, synchronized guidance, roadmap completion → M2 → A6.

External evidence, consulted through Firecrawl on 2026-10-20:

- [Tagged beta2 users' guide][beta2-guide]: environment modes, catalogue
  rejection versus missing executable, capture/echo, and broken-pipe options.
- [Beta2 release][beta2-release]: target release identity; release notes alone
  are not proof that lading integrates its APIs correctly.
- [Python 3.14 exec documentation][python-exec]: process replacement and
  explicit environment semantics. `execve` requires a resolved path; PATH
  lookup belongs to the `p` variants. This only supports the conditional shim
  discussion, not a claim of cross-platform parity.

## Intended policy and interfaces

R1: leave `CommandRunner(command, *, cwd=None, env=None, echo_stdout=True)`
returning `tuple[int, str, str]`. Always capture both streams; a non-zero child
exit is data. Empty argv remains `ValueError`. Actual launch `OSError` becomes
`CommandSpawnError` with the requested program, original reason, and chained
cause, preserving metadata/publish translations. `UnknownProgramError` and
`ForbiddenProgramError` remain preparation/authorization failures, not missing
binary errors. Resolver failures must remain distinguishable from actual spawn
failures. Do not add cuprum result objects to domain callers. M1 must include
an exception mapping table: empty input to `ValueError`; catalogue, scope, and
resolver failures to existing `LadingError` with the original cause; actual
spawn `OSError` to `CommandSpawnError`; non-zero exit to tuple data. Preserve
existing metadata/publish translations only for their existing spawn-failure
cases. No domain caller needs a cuprum exception import. Document any narrower
existing lading preparation error discovered during M1 rather than adding a new
hierarchy without need.

R2: production `env=None` inherits the parent, with the existing C-locale
normalization. A supplied mapping, including `{}`, replaces inheritance after
string conversion and locale normalization (`LC_ALL=C`, `LANG=C`,
`LANGUAGE=''`). Use beta2 `EnvMode.REPLACE` for the fully composed mapping;
ensure ambient cuprum scope overlays cannot reintroduce omitted keys. Cmd-mox
continues to compose its own inherited/filtered invocation environment first,
then passes that final mapping as exact replacement for real execution. No
parent dictionary is changed by adapter environment composition.

An exec shim is not selected for beta2's documented replacement API. If a
verified residual gap requires one, stop for a design deviation: specify an
isolated interpreter bootstrap, validated target resolved against intended
PATH/cwd, environment-carried values with no secret argv, inherited stdin or
explicit payload, signal/exit parity, target identity in logs, and a separate
unambiguous spawn-error channel. The bootstrap inherits the parent and is not
an isolation boundary. Never infer spawn failure from a target exit code.

R3: catalogue membership and execution scope are separate authorization checks.
Pass the intended catalogue explicitly to `sh.make`, and use an appropriately
narrow scope. Validate configured sccache and cmd-mox-resolved paths against
their authorized source, then register the exact executable identity in a local
catalogue. A matching basename alone is insufficient. Do not add arbitrary
discovered paths to the global catalogue or permit all programs. Separate
missing executable failures from unapproved identities; check-and-use
filesystem races remain possible and must not be advertised as sandbox
protection. Interpreter and fixture catalogues remain test-only.

Native execution, not only the conditional shim, must resolve bare names and
relative paths against the effective child PATH and requested cwd. Document
absent versus empty PATH behaviour without inventing a fallback to the parent's
PATH. Cover relative configured paths and symlink policy; lexical validation
alone does not establish authority. The configured `RUSTC_WRAPPER` and the
cmd-mox passthrough directive after existing PATH filtering are the respective
sources of authority, subject to existing validation. Beta2's scoped
`bind_executable` can retain logical identity and report `resolved_path`, but
it does not widen authorization. M1 must explain why exact-path registration is
selected here and how any future binding would retain the same trust rule.

R4: retain UTF-8 replacement decoding, stdout echo controlled by the caller,
always-on stderr echo, complete capture, and current unbounded echo-line
compatibility (`max_echo_line_bytes=None`). Prefer `RunOutputOptions` native
settings where equivalent. A text facade delegates writes and flush policy to
`write_to_relay_sink`, preserving encoding fallback, broken-pipe suppression,
and ADR-007 events. Expose no `.buffer` that lets cuprum bypass that facade;
only the existing helper may use the underlying sink's binary fallback. Inspect
`BrokenPipePolicy.BEST_EFFORT` for overlap so failure events are not emitted
twice. Do not retain process spawning or pipe-draining threads merely to
preserve relay. Make no total ordering promise across stdout and stderr.
Complete capture retains a stream's output in full and therefore carries a
potentially unbounded memory cost; this policy makes no bounded-memory claim
and introduces no new truncation limit. The cost is capture's, not echo's: with
`max_echo_line_bytes=None` cuprum builds no line limiter and writes each chunk
straight through, so -- with no observe hook active -- an unterminated line
adds no buffering on the echo path. Cuprum merges an enclosing scope's hooks
into the adapter's context, so an inherited hook keeps the line; the policy and
the 5.2 test both cover that case.

R5: keep arguments positional, leave command-specific construction in callers,
and preserve stdin distinctions (inheritance, empty text, and supplied data).
Keep cmd-mox IPC, namespace, PATH filtering, PWD, and reporting unchanged by
this policy. Synchronous and async execution must respect their existing
boundaries; an active event loop is not permission to nest `asyncio.run()`.
Avoid duplicate invocation logs and retain existing environment redaction and
duration metrics. No second generic runner abstraction is needed.

## Milestones and plateaus

### M1: record the policy and substantive decision

After approval, reread the current branch and beta2 dependency state. Sweep
existing helpers before describing any new abstraction. Reconcile the beta1
assessment with tagged beta2 behaviour in a dated addendum without rewriting
historical probe results. Record R1–R5 in design §7, preferably a new §7.6, and
correct adjacent examples or diagrams that imply incompatible contracts. Create
the ADR under `docs/adrs/` with the current `adr-nnnn-title-slug.md` convention
if the next number is free; otherwise use the next available number and update
all links. (Historical: it shipped as
`docs/adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md`; see
the Decision log for the renumbers.)

Follow the existing ADR structure: context and problem statement, decision
drivers, decision, and consequences. Explain alternatives: direct overlay fails
omission semantics; native replacement is preferred; an exec shim is
conditional; global environment mutation and a retained subprocess backend are
rejected. Link the ADR from §7 and `docs/contents.md` immediately.

Plateau: coherent policy documents, with R1–R5 mapped to A1–A5 review evidence.
Run all gates below and commit this atomic documentation change. Conformance
review must confirm no runtime/dependency modifications and no unsupported
beta2 or release claims. On failure, repair only the affected documentation;
leave the milestone open rather than committing failed gates.

### M2: synchronize guidance and record completion

Update `docs/developers-guide.md` with a concise internal adapter policy and
links to §7/ADR, clearly distinguishing intended implementation from current
execution. Review `docs/users-guide.md`; no consumer behaviour changes in this
documentation-only task, so record that no user-guide change is necessary
unless a misleading existing guarantee needs correction. Keep component
interface details in design §7 rather than inventing another architecture doc.

Reconcile roadmap §5 certification language against dated evidence and the
user's scope, retaining independent completed 5.1.4 work. Mark only 5.1.5 `[x]`
(done) after A1–A6 and gates pass; do not mark 5.2, later migrations, or
release acceptance done. Update this plan's progress and retrospective, and
commit the coherent documentation milestone. Recovery is a focused correction
or revert of that commit; never reset another checkout's work.

## Verification plan

This task introduces documentation, not executable logic or new axioms to prove
in a Rust extension. Its acceptance evidence is a traceable policy review plus
existing regression gates. Red-Green-Refactor is inapplicable to prose; the
observable substitute is reviewing each missing policy requirement before M1
and finding its explicit, consistent statement after M1. Deleting the
environment-mode decision or conflating catalogue and spawn errors must fail
that review. No string-presence test should impersonate semantic validation.

A1 checks concrete tuple/error examples: `(7, 'out', 'err')` stays data,
unregistered program is policy rejection, and registered missing executable
retains chained spawn failure. A2 checks `{}` versus `None`, absent versus
empty values, the C locale, scope overlays, and cmd-mox's composition boundary.
A3 checks configured absolute paths, same-basename rejection, narrow scope,
different parent/child PATH values, omitted versus empty PATH, relative targets
under cwd, and symlinks. Its downstream 5.2 test coverage must also pin the two
`RUSTC_WRAPPER` routes separately, each with its own negative control: a bare
name (and `./name`, which normalizes onto it) resolving from a non-empty `PATH`
that excludes `cwd`, and failing when only `cwd` holds the file; and a value
with a separator such as `bin/sccache` resolving from `cwd` and failing when
only `PATH` holds it. The non-empty `PATH` matters, because an empty `PATH`
would resolve from `cwd` and make that control pass for the wrong reason. A
missing or non-executable wrapper stays a `CommandSpawnError`, not a
preparation failure, so that case needs its own assertion too.

Empty `PATH` needs both of its own controls as well, because it is neither
"search nothing" nor the same as an absent `PATH`. A bare name present in the
child `cwd` must resolve under `PATH=""`. The negative control keeps `PATH=""`
and puts the executable in a separate directory that `PATH` does not name, so
the file exists on the machine but not in the directory an empty `PATH`
actually searches. That case reaches the adapter as `CommandSpawnError` with
the launch error chained, per §7.6.1; a raw `FileNotFoundError` assertion
belongs only to a direct cuprum or `subprocess` probe, not to the adapter
boundary.

The binding-inheritance case also needs a test, because it is the one way the
exact-path rule can be defeated. With the registered exact path authorized, an
enclosing `bind_executable` of that same `Program` must make the adapter refuse
the run rather than execute the bound file, whichever file the binding names --
including one equal to the registered path, so the test covers both. The
controls are the unbound case, which runs the registered file, and a binding of
an unrelated `Program`, which must have no effect. Measured on the pinned
cuprum: bound-same-program ran `/usr/bin/echo` and reported it as
`resolved_path`, while both controls behaved as required.

A1 also verifies each policy/resolution error maps to a lading-owned failure
with a retained cause. A4 checks complete capture with failed write/flush,
encoding fallback, and no raw buffer. A5 checks domain ownership and cmd-mox
responsibilities. A6 checks all links, target version, completion wording, and
the roadmap checkbox. Discharge these with reviewer notes identifying the
design/ADR paragraphs; any missing or contradictory case leaves the
corresponding item open.

External assumptions are beta2's documented modes/result/error interfaces,
Python environment/exec semantics, and the operating system's process API. They
are not formally proved by lading. Later runtime work must exercise the real
dependency boundary; source documentation and a mocked call are not integration
evidence. Native and pure-Python artefacts and supported platforms need their
own acceptance evidence before certification.

The following downstream test specification belongs to 5.2 and later work, not
to this documentation implementation. Reuse existing pytest seams in
`tests/unit/test_subprocess_runner_encoding.py`,
`tests/unit/test_subprocess_runner_logging.py`,
`tests/unit/test_cmd_mox_integration.py`, and
`tests/unit/utils/test_commands.py`. Before production changes, add the
smallest failing case, observe the intended failure, implement, and rerun it
plus the full gates. Cover happy, unhappy, and boundary cases above. Do not
leave expected-failure markers as acceptance evidence.

Use pytest-bdd for a future
`tests/bdd/features/command_runner_compatibility.feature`, with step bindings
under `tests/bdd/steps/test_command_runner_compatibility_steps.py`:

```gherkin
Feature: Preserve the command runner boundary
  Scenario: An explicit environment excludes inherited variables
    Given the parent has a sentinel absent from the supplied environment
    When a permitted real child runs with that explicit environment
    Then the child cannot see the sentinel
    And the parent environment is unchanged

  Scenario: A closed relay does not discard capture
    Given a permitted child writes stdout and stderr
    And the stdout relay raises BrokenPipeError
    When the runner completes
    Then both captured streams and the exit code remain available

  Scenario: Catalogue denial is not a missing executable
    Given a program is absent from the execution catalogue
    When the runner prepares the command
    Then preparation fails without spawning a process
    And no missing-Cargo diagnostic is produced

  Scenario: An enclosing observe hook changes the echo memory profile
    Given an enclosing scope registers an observe hook
    When a permitted child writes a long unterminated line
    Then the adapter registers no observe hook of its own
    And the inherited hook receives the child's final unterminated line
    And peak allocation for the run exceeds the same run without the hook
```

Run the future feature through
`uv run pytest tests/bdd/steps/test_command_runner_compatibility_steps.py` (one
command on one line). Reuse existing relay-observability feature coverage for
event semantics. End-to-end tests must exercise real cmd-mox passthrough and a
real child's env/cwd/stdin, including omitted `GITHUB_REF_NAME` and
`GITHUB_OUTPUT` in the uploader CLI boundary. Signal tests require bounded
cleanup and reaping.

For generated environment maps and positional argv, use Hypothesis to check
exact key/value preservation modulo documented locale normalization, omission,
and no mutation. Generate valid OS strings without NUL, include empty and
non-empty maps, classify collisions/omissions, and include explicit witnesses.
A seeded overlay-for-replacement fault must fail the sentinel test. Exercise
split UTF-8, invalid bytes, CRLF, and final unterminated output in relay cases;
assert per-stream order, not cross-stream order. Syrupy snapshots are suitable
for stable diagnostics and ADR-007 events alongside semantic assertions, with
paths/timestamps redacted; ordinary tuples do not need snapshots.

No Rust changes or new contractual business logic are introduced here, so
rstest, rstest-bdd, insta, proptest, kani, and verus are not dependencies of
5.1.5. If later scope introduces a pure contractual algorithm warranting proof,
revisit the plan and prefer a provable Rust boundary only with substantive,
satisfiable assumptions and a non-vacuous proof. Process integration itself
still requires real-process evidence.

## Concrete steps and validation

Run from the repository worktree root. Read `AGENTS.md` and verify
`git branch --show-current` before editing. Use the standard GitHub client as
`leynos`, clean command environments as required by AGENTS, and SSH for remote
Git operations. Never alter the other beta2-adoption worktree.

After each major milestone, stage intended Markdown files so the tracked-file
Markdown gate includes new documents. Delegate gates to one `scrutineer`, with
no overlapping gate in this worktree. Run these sequentially, each through
`tee` with Bash `pipefail` and a separate `/tmp` log:

```bash
set -e -o pipefail
make fmt 2>&1 | tee /tmp/fmt-lading-5-1-5.out
make check-fmt 2>&1 | tee /tmp/check-fmt-lading-5-1-5.out
make typecheck 2>&1 | tee /tmp/typecheck-lading-5-1-5.out
make lint 2>&1 | tee /tmp/lint-lading-5-1-5.out
make test 2>&1 | tee /tmp/test-lading-5-1-5.out
make markdownlint 2>&1 | tee /tmp/markdownlint-lading-5-1-5.out
make nixie 2>&1 | tee /tmp/nixie-lading-5-1-5.out
```

Each command must exit zero; pytest must report no unexpected failures, and
Markdown/diagram validation must finish successfully. Stop progression on a
failed gate, inspect its saved log, and rerun only after a justified fix.
Inspect formatter churn and exclude unrelated changes. Never hand-edit the
generated `typos.toml`; follow repository policy if its regeneration differs.
After formatting and final evidence updates, re-stage only the intended files.
Inspect both `git diff` and `git diff --cached`; the committed versions must
match the gated content. Recheck Markdown after final prose changes. Run
`git diff --check`, review the staged diff, and commit with a temporary message
file and `git commit -F`. Record gate outcomes here, not just commands.

### Recorded gate outcomes (2026-11-24)

The full seven-gate suite ran against `c33cea0`, the commit that first recorded
the policy. Every later head was re-gated on its own content before being
committed, each time with the six code-and-Markdown gates (`check-fmt`,
`markdownlint`, `nixie`, `test`, `lint`, `typecheck`) plus `fmt` where prose
changed; the fixes in `fc35b7a` and its successors were gated that way. The
table below is the milestone record, not a claim that its logs describe a later
head.

At `c33cea0`, one `scrutineer` ran the gates sequentially against the staged
candidate. All seven exited zero:

| Gate                | Result                                                                                   | Log                                  |
| ------------------- | ---------------------------------------------------------------------------------------- | ------------------------------------ |
| `make fmt`          | no-op on the second run; identical hashes across all seven files                         | `/tmp/fmt-lading-5-1-5.out`          |
| `make check-fmt`    | 537 files already formatted                                                              | `/tmp/check-fmt-lading-5-1-5.out`    |
| `make typecheck`    | `ty` reported all checks passed                                                          | `/tmp/typecheck-lading-5-1-5.out`    |
| `make lint`         | ruff clean, interrogate 100%, pylint 10.00/10 twice, skylos and duplication gates passed | `/tmp/lint-lading-5-1-5.out`         |
| `make test`         | 1412 passed, 30 skipped, 108 snapshots; contracts clean                                  | `/tmp/test-lading-5-1-5.out`         |
| `make markdownlint` | spelling gate regenerated `typos.toml` byte-identically; 41 files, 0 issues              | `/tmp/markdownlint-lading-5-1-5.out` |
| `make nixie`        | all diagrams validated                                                                   | `/tmp/nixie-lading-5-1-5.out`        |

The first `fmt` run in this milestone reflowed prose and re-padded the new
tables; that churn was inspected, found to be pure formatting, and is in the
commit. The earlier planning logs used a `-2` suffix for a second formatting
run; no such file exists for this milestone.

`git status` showed exactly the seven intended Markdown paths,
`git diff --cached --check` was clean, and `git diff --cached --name-only`
contained no non-Markdown file, so the committed content is the gated content.

### Hosted CI result and the queue delay it survived

Hosted CI passed on head `4536ac6`, in run
[45505240792](https://github.com/leynos/lading/actions/runs/45505240792):
`lint-test` green in 2 min 43 s and `build-dist` green in 11 s, with CodeScene
Code Health Review and Gecko Security Review also passing. That run is the
branch's hosted evidence, and it agrees with the local gates above.

Getting there took far longer than the change deserved, and the reason was
infrastructure rather than code. Every earlier run on this branch was either
cancelled by a later push, because `.github/workflows/ci.yml` sets
`cancel-in-progress` for pull requests, or left queued with no runner assigned.
At the worst point the current head's run had been queued for over two and a
half hours with `runner_name: ""` and zero steps executed, while
`repos/leynos/lading/actions/runs` showed no job in progress anywhere in the
repository: even a push to `main` sat unpicked for over an hour, and the same
stall affected `leynos/episodic`, `leynos/vtcode` and `leynos/cuprum`.
`www.githubstatus.com` reported Actions as "Normal" throughout, so no published
incident explains it.

Two consequences are worth keeping. First, a cancelled run is not a failed run:
no CI job on this branch ever failed, and the cancellations carry zero executed
steps, so they carry no verdict rather than a negative one. Second, a green
local suite is still not a hosted pass; this plan treats run 45505240792 as the
evidence, not the local gate table.

### Acceptance discharges (A1–A6)

Each review note names the paragraph that states the requirement and the
measurement, where one exists, that supports it. All six are discharged; no
case was left open and no contradiction was found between the design, the ADR,
and the assessment addendum.

- **A1 (R1: tuple, non-zero data, failure mapping).** Design §7.6.1 and ADR-015
  "Result and failure classification" state the tuple result, that a non-zero
  exit is data, and the ordered mapping. Measured: a child exiting 7 returned a
  `CommandResult` with `exit_code == 7` and `ok == False`, not an exception;
  catalogue rejection raised `UnknownProgramError`; a registered but absent
  executable raised `FileNotFoundError`; `ForbiddenProgramError` was confirmed
  to be an `OSError` subclass, which is why the mapping is ordered rather than
  inferred. Every policy and resolution error is mapped to a lading-owned
  failure with its cause retained, and the one new type is named and deferred
  to 5.2.1 rather than introduced here.
- **A2 (R2: inheritance, replacement, locale, cmd-mox).** Design §7.6.2.
  Measured: `env=None` inherited under the default `OVERLAY`; a supplied
  mapping and `{}` replaced under `REPLACE`; a parent sentinel and an ambient
  scope overlay were both absent under `REPLACE` while `os.environ` was
  unchanged; the child's key set was exactly the supplied keys plus `LC_ALL`,
  `LANG` and `LANGUAGE`; absent and empty `PATH` were distinguished. The
  cmd-mox composition boundary is stated as a separate step in the same
  subsection and in ADR-015.
- **A3 (R3: authorization and resolution).** Design §7.6.3. Measured: an
  absolute configured path ran when registered and was rejected when only a
  same-basename different path was registered; nested catalogue scopes
  intersect rather than union, so a separate local catalogue is denied while an
  outer one lacking the path is active, which is why the policy requires one
  per-invocation catalogue activated and built from together; an enclosing
  narrower `ScopeConfig(allowlist=...)` is preserved; a relative `PATH` entry
  was anchored to the child's `cwd` when supplied and to the parent's directory
  otherwise; an absent `PATH` fell back to the platform default search path,
  while an empty `PATH` was initially recorded as a failure and is not one --
  re-measured, it resolves a bare name from the child's `cwd` and fails only
  when the file is absent, in both directions; `./tool` resolved against `cwd`
  when supplied and against the parent's directory otherwise, succeeding only
  where the file existed; a symlinked binding reported the configured path.
  `detect_wrapper` accepts a bare or relative `RUSTC_WRAPPER`, so the design
  adds a resolve-then-register step rather than assuming an absolute value.
  `bind_executable()` preserved identity, did not widen authorization, and did
  not narrow it to the bound file either: a permitted logical `Program` bound
  to an unrelated executable ran it unchecked. The design states that asymmetry
  and why exact-path registration ties authorization to the file. The
  check-and-use race is stated as a limitation, not a guarantee.
- **A4 (R4: relay and capture).** Design §7.6.4. Measured: a text sink that
  raised `UnicodeEncodeError` produced one fallback record with full capture;
  invalid UTF-8 was replaced, split sequences reassembled, and a final
  unterminated line preserved; a sink exposing `.buffer` bypassed the text path
  entirely, which is why the facade must not expose one; a facade that absorbed
  `BrokenPipeError` produced no `relay_fallbacks` entry while one that let it
  escape produced exactly one. The unbounded memory cost is stated rather than
  claimed away, and is attributed to capture: with `max_echo_line_bytes=None`
  cuprum builds no line limiter and writes chunks straight through, so the echo
  path adds no buffering of its own. Both opt-ins' test homes are named
  separately, since `test_cuprum_policies.py` covers `EnvMode` and
  `test_cuprum_echo_policies.py` covers `BrokenPipePolicy`.
- **A5 (R5: ownership, cmd-mox, one adapter).** Design §7.6.5. Domain error
  translation stays with `metadata` and `publish_execution`; cmd-mox keeps its
  IPC, namespacing, `PATH` filtering, `PWD`, stdin and reporting, with only the
  real invocation moving; positional arguments, three stdin meanings, one log
  record and one adapter are stated. `bump_lockfile_regeneration`'s cause-based
  label is recorded as an obligation for 5.2.1.
- **A6 (links, version, completion wording, checkbox).** Every cross-document
  anchor was resolved programmatically after formatting: design §7.6,
  assessment §9 and the developer-guide subsection each exist and resolve. The
  ADR number is 015: 010 and 011 were already allocated when the decision was
  first recorded as 012, and three successive rebases for merge found main
  holding 012 (bump confinement), 013 (publish registry credential checks) and
  014 (documentation rewrite diffs), so it was renumbered each time (see the
  Decision log). The target version is stated as `cuprum==0.2.0b2` throughout.
  Completion wording is bounded: roadmap 5.1.5 is `[x]` with evidence, 5.2 and
  later stay open, and the phase preamble no longer claims certification.

No string-presence test was used as semantic validation; each item above cites
a paragraph and, where the claim is about cuprum, the measurement behind it.

## Idempotence and recovery

Documentation edits and checks can be repeated. Recheck ADR numbering and
existing paragraphs before adding duplicates. Gates may update local tool
caches and lockfiles; inspect status and never include unrelated generated
changes. A failed gate does not authorize changing runtime code in this plan.
Preserve logs and report baseline/tooling failures precisely. Do not certify
unrun or failed checks, bypass compiler admission, or use `/tmp` for builds.

## Artefacts and notes

The branch is `5-1-5-record-adapter-compatibility-policy`, tracking
`origin/5-1-5-record-adapter-compatibility-policy`. This section described the
planning-only stage and is kept as history: it asked for a draft PR titled
`Plan: Record adapter compatibility policy (5.1.5)`, with the session link in a
final `## References` section and the roadmap checkbox left open. All of that
was true of the planning PR and was superseded by implementation: the title's
`Plan:` prefix was dropped, the PR became ready once validation and the
assessment cleared, and roadmap 5.1.5 is checked. Do not reinstate the draft
state or the open checkbox from this note.

Revision note (2026-10-20): initial plan incorporates repository reconnaissance
and beta2 research. Native replacement supersedes the beta1 shim assumption;
implementation and release validation remain explicitly open.

[beta2-guide]: https://github.com/leynos/cuprum/blob/v0.2.0-beta2/docs/users-guide.md
[beta2-release]: https://github.com/leynos/cuprum/releases/tag/v0.2.0-beta2
[python-exec]: https://docs.python.org/3.14/library/os.html#os.execve

Revision note (2026-10-20, expert review): Pandalump and Telefono required
native PATH/cwd witnesses and explicit lading-facing exception mapping.
Doggylump reinforced spawn-versus-policy diagnostics. Dinolump required
fail-fast gates and restaging; Buzzy Bee requested explicit memory costs.
Wafflecat supported native replacement over a needless shim. All findings are
incorporated; downstream runtime validation remains open.
