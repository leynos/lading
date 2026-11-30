# Forbid a dirty working tree by default during `lading publish --live`

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & Discoveries`, `Decision Log`,
and `Outcomes & Retrospective` must be kept up to date as work proceeds.

Status: COMPLETE (merged as `fbfdcbe2` on 2026-11-30)

## Purpose / big picture

Issue [#378](https://github.com/leynos/lading/issues/378) reports that
`lading publish --live` uploads crates from a dirty working tree unless the
operator remembers `--forbid-dirty`, whose default is `False` in both modes
(`lading/cli_options.py`, `forbid_dirty: ... = False`; `cli.py` passes
`allow_dirty=not flags.forbid_dirty` to `cargo package`). A live publish is
irreversible: a version uploaded from uncommitted changes cannot be replaced,
only yanked, and the uploaded `.crate` will not match any commit or tag.

The defect was observed while releasing `leynos/ortho-config` v0.10.0 with
lading at `b7718524`; the release used an explicit `--forbid-dirty` from a
clean worktree, but nothing would have stopped a run without it. Behaviour is
unchanged on `main` at `56339d9`.

After this change, `lading publish --live` on a dirty tree fails before the
pre-flight, lists the dirty paths relative to the repository root, and names
the explicit opt-out. Dry runs keep today's permissive default, where
rehearsing uncommitted work is useful. The opt-out is `--no-forbid-dirty`;
using it in live mode logs one WARNING that Lading skips the check, passes
`--allow-dirty` to Cargo, and may upload versions that match no commit. The
success criterion is observable through the CLI: a live publish in a dirty
repository exits non-zero with the dirty paths on standard error and never
invokes `cargo package` or `cargo publish`; the same command with
`--no-forbid-dirty` warns and proceeds.

## Constraints

- Default to forbidding a dirty tree only in `--live` mode. Do not change the
  library default: `PublishOptions.allow_dirty` stays `True`, so direct callers
  keep their current behaviour and must opt into the guard.
- Add no environment variable and no `[publish] forbid_dirty` configuration
  key. The mode-dependent default belongs to the CLI adapter alone.
- `--forbid-dirty` and `--no-forbid-dirty` are both accepted. An explicit
  value wins over the mode default in both directions.
- The guard runs before the pre-flight and independently of
  `--skip-preflight`. It runs before workspace loading for direct callers of
  `publish.run()`.
- The guard reports at most 20 dirty entries plus a remainder count. Git's
  porcelain v1 NUL-delimited format must be parsed by status columns, not by
  splitting lines of text, so paths containing spaces and rename records are
  reported accurately.
- No new metric is added. The existing `publish.preflight` counter and
  `publish.preflight.duration` observation exclude guard time and guard
  failures, because the guard now runs before that stage.
- All code comments and documentation use en-GB-oxendict spelling.
- No new external dependency. No single code file may exceed 400 lines.

## Tolerances (exception triggers)

- Scope: if the implementation (excluding tests, snapshots, and documentation)
  requires changes to more than 6 files or more than 300 net lines, stop and
  escalate.
- Interface: if removing `allow_dirty` from `PreflightRequest` breaks a public
  caller outside this repository, stop and escalate. The dataclass is an
  internal pre-flight input and its only in-repository constructor is
  `publish.py`.
- Behaviour: if a real Git repository reports a rename or spaced path in a
  format the parser cannot render faithfully, stop and escalate with the raw
  `git status --porcelain=v1 -z` bytes rather than guessing.
- Iterations: if the focused publish suite still fails after three fix
  attempts on any milestone, stop and escalate.
- Ambiguity: if Cyclopts changes the tri-state resolution semantics within the
  pinned `>=4.25.3,<5` range, pin the observed behaviour in a test and stop if
  it contradicts the intended mode defaults.

## Risks

- Risk: parsing `git status --porcelain=v1 -z` naively corrupts paths that
  contain spaces or rename records. Severity: high. Likelihood: medium.
  Mitigation: split only on NUL, keep the two status columns, and consume the
  following record as the rename source when either column is `R` or `C`.
- Risk: moving the guard out of the pre-flight changes the skip message and
  the metrics scope. Severity: medium. Likelihood: certain. Mitigation: update
  the skip-line snapshot tests, document the metrics scope in the developers'
  guide, and assert the guard still runs when the build checks are skipped.
- Risk: BDD and E2E doubles still expect `git status --porcelain` and
  `--allow-dirty` in live mode, so tests could pass for the wrong reason.
  Severity: medium. Likelihood: high. Mitigation: update every stub to the
  NUL-delimited form and match `--allow-dirty` to the resolved option; add a
  scenario that asserts Cargo is never invoked when the guard fails.
- Risk: the live-mode default makes existing live scenarios dirty because
  their simulated `git status` returns a dirty record. Severity: medium.
  Likelihood: medium. Mitigation: register a clean NUL-delimited Git response
  for scenarios that intend to proceed, and give dirty scenarios explicit
  intent.
- Risk: documentation drifts because the users' guide currently describes the
  guard as opt-in in both modes. Severity: low. Likelihood: certain.
  Mitigation: update the users' guide, developers' guide, design document, and
  roadmap in the same change, and add a migration note for the live default.

## Progress

- [x] (2026-11-30) Confirmed the issue against `main` at `f65a83de`: the CLI
  forwards `allow_dirty=not flags.forbid_dirty`, whose default is `False` in
  both modes. Renamed the branch and recorded it on issue #378.
- [x] (2026-11-30) Wrote the failing BDD and E2E scenarios and observed the
  expected red state: the dirty live publish exited 0, the opt-out scenario
  emitted no warning, and the BDD stubs still expected `--allow-dirty` in live
  mode.
- [x] (2026-11-30) Extracted the guard into
  `lading/commands/publish_worktree.py`, called it from `publish.run()` before
  the pre-flight, and added the live-mode opt-out warning. Removed
  `allow_dirty` from `PreflightRequest` and the tree clause from the skip
  message.
- [x] (2026-11-30) Made `PublishFlags.forbid_dirty` tri-state and resolved it
  against the publish mode in `cli._resolve_allow_dirty`. Pinned the mode ×
  flag matrix, the repeated/opposing spelling rejection, and the help text.
- [x] (2026-11-30) Added unit, BDD, and E2E coverage, moved the dirty and
  non-repository snapshots, and reconciled the users' guide, developers' guide,
  design document, roadmap, and migration guide.
- [x] (2026-11-30) Ran every commit gate: `make check-fmt`, `make lint`,
  `make test` (2126 passed, 29 skipped, 115 snapshots), `make typecheck`,
  `make spelling`, `make markdownlint`, and `make nixie` all passed.
- [x] (2026-11-30) Rebased onto main after the staging-exclusion change,
  resolved the `publish.py` and `pyproject.toml` conflicts, and re-ran every
  gate on the rebased candidate.
- [x] (2026-11-30) Addressed two rounds of local CodeRabbit review: explicit
  untracked and submodule modes, scrubbed Git repository selectors, and a
  re-check after workspace discovery before staging.
- [x] (2026-11-30) Addressed the pre-ready assessments: index-flagged files are
  verified against their stage-zero entries across the repository, and
  non-UTF-8 paths fail closed without lossy output.
- [x] (2026-11-30) Split the index probe into
  `lading/commands/publish_worktree_index.py` and the guard tests into a shared
  helper plus two modules, keeping every file below the 400-line rule. The
  assessment-driven hardening exceeded the plan's 300 net-line tolerance; this
  is recorded as an explicit scope exception in the Decision Log.
- [x] (2026-11-30) Addressed the final assessment round: the repository root
  keeps trailing spaces and newlines, the executable check uses Git's owner
  bit, initialized submodules are verified recursively, non-UTF-8 or
  unverifiable gitlinks fail closed, and the oversized CLI and E2E test modules
  are split. The remaining test-file size debt predates this change and is
  recorded as a prerequisite exception.
- [x] (2026-11-30) Published the pull request, obtained clear pre-ready
  ExecPlan and original-issue assessments on `a59f628c`, and entered formal
  review.
- [x] (2026-11-30) Answered every inline finding from the formal review on
  `58beb43e`, landed the code fixes in `8419de8b` and the documentation fixes in
  `1ac9f55a`, and reconciled the pre-merge table.
- [x] (2026-11-30) Replayed the branch onto `main` at `4c367330`, which added
  the live credential gate. `publish.py` runs the tree guard first, then
  resolves registry credentials for a live publish, then the pre-flight, and
  re-checks the tree after workspace discovery; a live publish that passes the
  guard resolves credentials before the pre-flight. E2E `run_cli` now supplies
  a temporary `CARGO_HOME` with a fake token, and `subprocess.run` replaces the
  child environment, because a live publish resolves credentials before it does
  anything else.
- [x] (2026-11-30) Re-ran all seven gates on the replayed head
  (`ccf5c37f`): `make check-fmt`, `make lint`, `make typecheck`, `make test`
  (2378 passed, 29 skipped, 124 snapshots), `make spelling`,
  `make markdownlint`, and `make nixie` all passed.
- [x] (2026-11-30) Extracted `_publish()` from `run()` after CodeScene flagged
  the coordinator as a Large Method once the credential gate was merged in.
  CodeScene passes again on `e238bfd8`.
- [x] (2026-11-30) Addressed the review on `3d5bd23d`: the E2E child now
  runs under `subprocess.run`, which replaces the environment instead of
  merging it, so a host `CARGO_REGISTRY_TOKEN` cannot survive the fixture; the
  index guard fails closed on a lossily decoded symlink target; and the design
  and this plan state the resolved policy and stage order accurately.
- [x] (2026-11-30) Replayed onto `main` at `27c98b55` after the per-crate
  outcome reporting rework, merging the guard into `_prepare_publication` and
  moving main's `--summary-json` case alongside this branch's publish flag
  tests. Re-ran every gate.
- [x] (2026-11-30) Merged as `fbfdcbe2`. The required `lint-test` and
  `build-dist` checks passed on `ee7901d9`, the review was approved, and every
  inline thread was resolved.

## Surprises & Discoveries

- Observation: Cyclopts 4.25.3 rejects a repeated `--forbid-dirty`, a repeated
  `--no-forbid-dirty`, and both opposing spellings in either order with
  `RepeatArgumentError`; it does not silently let the last spelling win. The
  mode × flag matrix test pins this behaviour so the resolved tri-state cannot
  change silently.
- Observation: the CLI loads the workspace graph in `_run_with_context` before
  calling `publish.run()`, so the guarded live path still performs the
  configured `cargo metadata` discovery. The "before workspace loading"
  guarantee is therefore a property of direct `publish.run()` callers; the
  acceptance assertion is that no pre-flight, package, or publish command runs.

## Decision Log

- Decision: resolve the live/dry-run default in the CLI adapter with a
  tri-state `PublishFlags.forbid_dirty`, mirroring
  `--allow-unpublished-workspace-deps`, rather than changing the
  `PublishOptions` default or adding configuration. Rationale: the mode is a
  CLI concept; library callers should keep an explicit policy and the
  configuration schema should not grow. Date: 2026-11-30.
- Decision: move the guard from `publish_preflight` into a new
  `publish_worktree` stage called by `publish.run()` before
  `_run_preflight_checks`. Rationale: the guard must run regardless of
  `--skip-preflight` and must not be counted inside `publish.preflight`, whose
  meaning is the compilation-heavy check stage. Date: 2026-11-30.
- Decision: accept `--no-forbid-dirty` as the opt-out instead of a separate
  `--allow-dirty` flag. Rationale: Cyclopts derives the negative form from the
  tri-state declaration, the help text shows both spellings, and the positive
  and negative forms remain a single option. Date: 2026-11-30.
- Decision: emit the live opt-out WARNING from `publish.run()` rather than the
  CLI. Rationale: library callers that pass `allow_dirty=True` in live mode
  need the same warning; emitting it in the command layer keeps one message for
  both entry points and keeps ordinary dry runs silent. Date: 2026-11-30.
- Decision: do not add guard metrics. Rationale: the issue does not ask for
  them, and `publish.preflight` already has a documented mode/source schema;
  silently widening it would change the meaning of existing observations. Date:
  2026-11-30.
- Decision: keep `[publish] forbid_dirty` out of scope. Rationale: the issue
  lists it as optional, the CLI default resolves the reported defect, and a
  configuration key would need a precedence contract with the mode default that
  the issue does not define. Date: 2026-11-30.
- Decision: harden the guard against repository configuration and environment
  redirection. Pass `--untracked-files=normal` and `--ignore-submodules=none`,
  remove inherited `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`,
  `GIT_OBJECT_DIRECTORY`, and `GIT_COMMON_DIR` from the guard environment, and
  repeat the guard after the pre-flight and workspace discovery, immediately
  before staging. Rationale: two rounds of local CodeRabbit review showed ways
  the single early check could be bypassed: `status.showUntrackedFiles` or
  `submodule.<name>.ignore` hiding dirty content, an inherited selector
  pointing Git at another repository, and an auxiliary build or
  `cargo metadata` rewriting the tree before staging. The explicit modes keep
  Git's default behaviour while overriding a display preference. Date:
  2026-11-30.
- Decision: verify index-flagged files against their stage-zero entries and
  fail closed on non-UTF-8 names. Rationale: two rounds of pre-ready ExecPlan
  and original-issue assessment showed that `assume-unchanged` and
  `skip-worktree` hide tracked modifications from `git status`, including
  deletions, executable-bit changes, and symlink changes, and that the UTF-8
  replacement decoding cannot report non-UTF-8 paths faithfully. The probe runs
  from the repository root, compares content, executable bit, type, and
  existence, treats an absent `skip-worktree` path as sparse but an absent
  `assume-unchanged` path as a deletion, and fails closed for an index-flagged
  path whose name is not valid UTF-8. A visible path containing the replacement
  character also fails closed. Taking a second, line-oriented status snapshot
  was rejected because it could disagree with the snapshot that caused the
  refusal, and a literal U+FFFD is indistinguishable through the string-based
  runner, so failing closed is the only safe single-snapshot policy. Date:
  2026-11-30.
- Decision: accept a scope exception for the assessment-driven hardening. The
  plan set a 300 net-line tolerance, but repeated pre-ready assessments
  required repository-wide index probing, mode/type/symlink comparison, and
  non-UTF-8 fail-closed handling. The functionality stays within the issue's
  acceptance criteria and does not expand the CLI or configuration surface. The
  400-line repository rule is preserved by splitting
  `publish_worktree_index.py` out of `publish_worktree.py`. Date: 2026-11-30.
- Decision: preserve trailing spaces in the repository root, compare the
  owner-executable bit, and verify initialized submodules recursively. Git
  records only the owner execute bit, so a `0755` to `0654` change is real; a
  gitlink is a directory whose submodule `HEAD` must match the index entry, and
  an initialized submodule is verified with the same guard. A gitlink directory
  without `.git` is skipped only when it is absent or empty; content-bearing
  directories and non-directory type changes fail closed. The oversized
  preflight test module is split into `test_run_preflight.py` and
  `test_run_dirty_policy.py`. Date: 2026-11-30.
- Decision: record the remaining test-file size debt as a prerequisite
  exception. `tests/bdd/steps/test_publish_given_steps.py` (403 lines at the
  base), `tests/bdd/steps/test_publish_infrastructure.py` (542 at the base), and
  `tests/unit/publish/test_preflight_skip.py` (442 at the base) already
  exceeded the 400-line rule before this change and grow only where the guard's
  BDD and skip coverage requires it. Splitting them is repository-wide cleanup,
  not part of issue #378. Every module this change created or split is under
  400 lines, including `test_cli_flags.py`, `test_cli_publish_flags.py`,
  `test_e2e_steps.py`, and `test_e2e_dirty_steps.py`. Date: 2026-11-30.

## Outcomes & Retrospective

Delivered behaviour:

- `lading publish --live` now fails before the pre-flight on a dirty tree and
  lists up to twenty dirty paths relative to the repository root, with a
  remainder count. Renames render as `old -> new`, and paths containing spaces
  are preserved.
- Dry runs keep the permissive default. An explicit `--forbid-dirty` forces
  the check in either mode, and `--no-forbid-dirty` allows a live publish from
  a dirty tree with one WARNING and `--allow-dirty` passed to Cargo.
- The library default `PublishOptions.allow_dirty = True` is unchanged, so
  direct callers keep their existing policy. They receive the same live-mode
  WARNING when they allow a dirty tree.
- The guard is a separate stage called by `publish.run()` before
  `_run_preflight_checks()` and independently of `--skip-preflight`, then again
  after workspace discovery and immediately before staging. The second check
  catches an auxiliary build command or `cargo metadata` that rewrites a
  tracked file or generates a lockfile. The `publish.preflight` metrics exclude
  both checks' time and failures.
- Changes hidden by `assume-unchanged` or `skip-worktree` are detected across
  the repository by comparing content, executable bit, file type, and existence
  with the stage-zero index entry. An absent `skip-worktree` path is a
  sparse-checkout entry; an absent `assume-unchanged` path is a deletion.
  Non-UTF-8 visible dirty paths and index-flagged paths with such names fail
  closed without a second snapshot or lossy output.

Evidence:

- `make check-fmt`, `make lint`, `make test`, `make typecheck`,
  `make spelling`, `make markdownlint`, and `make nixie` passed sequentially on
  the candidate replayed onto `main` at `27c98b55`. The test gate reported 2468
  passed, 30 skipped, and 125 snapshots passed.
- The duplication gate reported the new module's import preamble as a family
  with `lockfile.py`. It is recorded with a reasoned exception because the
  matched region is the mandated stdlib import block, not shared logic.
- The BDD suite covers the live refusal, the live opt-out warning and Cargo
  flag, and the permissive dry-run default. The E2E suite covers a real Git
  repository with modified manifests, an untracked file, a staged rename, and a
  spaced path.

Retrospective: moving the guard out of the pre-flight was the key structural
decision. It removed the awkward `allow_dirty` policy from the pre-flight
input, kept the skip contract honest, and made the metrics scope unambiguous.
The CLI tri-state mirrors the existing `--allow-unpublished-workspace-deps`
pattern, so the mode-dependent default lives in exactly one adapter function.

## Context and orientation

- `lading/cli_options.py` declares `PublishFlags` and the Cyclopts
  `Parameter` objects.
- `lading/cli.py` owns `_publish_options()` and the command adapters.
- `lading/commands/publish.py` owns `PublishOptions` and `run()`.
- `lading/commands/publish_preflight.py` owns `PreflightRequest` and the
  pre-flight check orchestration.
- `lading/commands/publish_pipeline.py` decides whether `cargo package` and
  `cargo publish` receive `--allow-dirty`.
- `tests/unit/publish/` holds the publish unit tests and snapshots.
- `tests/bdd/features/cli.feature` and `tests/bdd/features/publish.feature`
  exercise the CLI through cmd-mox doubles.
- `tests/e2e/features/e2e.feature` exercises a real Git repository with
  stubbed cargo commands.
- `docs/users-guide.md`, `docs/developers-guide.md`,
  `docs/lading-design.md`, and `docs/roadmap.md` carry the public, maintainer,
  design, and delivery contracts.

## Milestones

1. Guard extraction and live warning (red tests first).
2. CLI tri-state resolution and help text.
3. Behavioural and end-to-end coverage.
4. Documentation, roadmap, and gate completion.

## Acceptance commands

Run these sequentially for the candidate worktree:

```bash
make check-fmt
make lint
make test
make typecheck
make spelling
make markdownlint
make nixie
```
