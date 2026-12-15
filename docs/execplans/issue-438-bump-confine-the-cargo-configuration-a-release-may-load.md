# Confine the Cargo configuration a bump release may load

Status: COMPLETE

Issue: confine the Cargo configuration a release may load.[^issue]

Lody session: the working session for this plan.[^lody]

## Purpose

`lading bump` runs `cargo metadata` and `cargo update` from the workspace root.
Cargo merges configuration from every source it can see, and any of those
sources can replace a registry under `[source]` or set `credential-provider`,
which runs an arbitrary command as the invoking user. The write-target
confinement preflight added for issue #409 proves which paths a plan may write,
but it does not govern Cargo, so a planted `.cargo/config.toml` in an untrusted
checkout can execute commands during a release.

After this change `lading bump` establishes an explicit trust decision before
the first Cargo launch, runs every bump-owned Cargo invocation through one
isolated session, and refuses by default. A maintainer who has reviewed the
workspace configuration opts in with `--trust-workspace-cargo-config`.

## Conformance basis

- Upstream issue `leynos/lading#438`, including the accepted CodeRabbit plan
  attached to it.
- ADR-012 (confine bump write targets) and its amendment for Cargo
  configuration lockfile overrides.
- `AGENTS.md` quality gates, documentation maintenance, and architecture
  boundaries.

## Invariants and failure modes

- No bump-owned Cargo process starts before the configuration source graph has
  been validated.
- Without consent, any selected Cargo configuration file outside the workspace
  root, and any selected workspace-root configuration file, refuses the run.
- With consent, only the canonical workspace root `.cargo` configuration and
  its validated in-workspace includes are approved. Ancestor directories and
  `/etc/cargo/config.toml` are refused; the ambient Cargo home is excluded by
  replacement (the child runs with a private home) rather than refused.
- Every Cargo invocation in one bump uses the same replacement environment: a
  private temporary `CARGO_HOME` outside the checkout, an absolute `PATH`
  filtered of checkout entries, and no inherited Cargo, Rust wrapper, registry
  token, or Git configuration variables.
- The trust graph is rechecked before every Cargo spawn and before commit.
- A planned write that would modify an approved or potential configuration
  input is rejected before it is committed.
- `--no-rebuild-lockfiles` still skips lockfile-specific validation, but its
  discovery still goes through the trust preflight and the isolated session.
- Dry runs stay lock-free and read-only.

## Milestones

- EP-M1 (source graph): shared Cargo configuration selection and include
  traversal (`bump_cargo_config_sources.py`), consumed by both the lockfile
  override check and the trust preflight.
- EP-M2 (trust decision): `bump_cargo_trust.py` approves or refuses the source
  graph, records content digests, emits provenance, and rejects
  write-plan/config collisions.
- EP-M3 (session): `bump_cargo_session.py` owns the private Cargo home and the
  replacement environment, wraps the selected runner, and rechecks drift at
  each Cargo boundary.
- EP-M4 (wiring): `BumpOptions.trust_workspace_cargo_config`, the CLI flag, and
  bump-owned discovery under the session; `cli.bump` stops loading the
  workspace before the trust decision.
- EP-M5 (evidence): unit refusal/consent tests, real-Cargo integration for
  refusal and approved vendored source replacement, and documentation.

## Decisions

- Confinement is the default; workspace trust requires explicit consent
  (`--trust-workspace-cargo-config`), and neither CLI nor library consent can
  be granted through `lading.toml` or an environment variable.
- Approved files stay in place and Cargo runs at the canonical workspace root
  with a replacement environment. Copying or rewriting configuration would have
  to reproduce Cargo's config-relative path rules.
- `/etc/cargo/config.toml` is treated as a conservative Unix policy check: it
  refuses when present or unprovable, probed through an injectable seam.
- The lockfile planner and regenerator receive the same replacement mapping the
  runner executes with; the ambient `CARGO_RESOLVER_LOCKFILE_PATH` refusal is
  retained even though the variable is stripped from children.
- Arbitrary caller-supplied lockfile repositories are trusted programmatic
  code; the built-in Cargo adapter is rebound to the session.

## Acceptance commands

The targeted unit suites:

```bash
uv run --locked pytest \
  tests/unit/test_bump_cargo_config_sources.py \
  tests/unit/test_bump_cargo_trust.py \
  tests/unit/test_bump_cargo_session.py \
  tests/unit/test_bump_lockfile_config.py \
  tests/unit/test_cli_bump_flags.py \
  tests/unit/test_cli_dispatch.py \
  tests/unit/test_bump_preflight_cli.py \
  tests/unit/test_bump_plan_execution_cli.py
```

The real-Cargo integration lanes:

```bash
uv run --locked pytest -rs tests/integration/test_bump_confinement_cargo.py
uv run --locked pytest -rs tests/integration/test_bump_cargo_trust_cargo.py
```

The full repository gates: `make check-fmt`, `make lint`, `make typecheck`,
`make test`, `make markdownlint`, and `make nixie`.

## Progress

- [x] EP-M1 source graph: `lading/commands/bump_cargo_config_sources.py`,
  shared with `bump_lockfile_config.py`.
- [x] EP-M2 trust decision: `lading/commands/bump_cargo_trust.py`.
- [x] EP-M3 session: `lading/commands/bump_cargo_session.py`.
- [x] EP-M4 wiring: `BumpOptions.trust_workspace_cargo_config`, the CLI flag,
  and bump-owned discovery under the session; `cli.bump` no longer preloads the
  workspace.
- [x] EP-M5 evidence and documentation: unit and real-Cargo integration tests,
  the users' guide, the design note, and ADR-019.

## Review round 1 (CodeRabbit `--agent`)

Findings to action, grouped. All are now addressed:

- New modules: `bump_cargo_config_probe` (probing + single-read parse/digest),
  `bump_cargo_freshness` (rechecks + system probe), `bump_cargo_config_overlap`
  (write-plan overlap), `bump_cargo_wiring` (session binding). Every module is
  now under 400 lines.

- File-size limits (400 lines): split `bump_cargo_config_sources` (546) into a
  probing module and an include-grammar/traversal module, and move
  `reject_config_write_overlap` out of `bump_cargo_trust` (411) to the
  write-plan boundary.
- Correctness:
  - Refuse an `ancestor`-role source by provenance, not only by resolved path.
  - `require_fresh_trust` must re-scan the selected chain so a new configuration
    file created after the decision is caught, not only changed recorded files.
  - Parse and hash each source from the same bytes so the include graph and the
    digest describe one observation.
  - A changed approved-file destination must raise `BumpPreflightError`, not
    `KeyError`.
  - `_session_repository`/`_base_runner` must rebind only the exact
    `CargoLockfileRepository`, preserving caller subclasses.
  - A same-version retry after a freshness refusal must not report success with
    a
    stale lockfile: name the repair step in the freshness error.
  - `config_file` must stop after the first selected regular candidate, so a
    `config.toml` directory beside a valid legacy `config` is not rejected.
  - Reject a repeated include (diamond or duplicate) within one configuration
    layer, matching Cargo.
  - Select an external temporary parent for the session before allocating, so a
    checkout-local `TMPDIR` does not just fail.
- Doc/style: second-person in the users' guide; footnotes for ADR/ExecPlan
  references; document the ancestor-configuration recovery path.
- Tests: compare file bytes in the refusal test; keep the shared stdout
  assertion for the bump dispatch case.

Unverified findings:

- Whether metadata and update can observe different Cargo homes — refuted by
  inspection (both go through the session runner, which passes one environment)
  and covered by `test_metadata_and_update_observe_the_same_cargo_home`.
- Standalone planning ambient-override fallback — tightened so a standalone
  caller that supplies its own mapping without the variable is honoured, and
  only a confined session (`trust` set) also reads the ambient value.

## Review round 2 (CodeRabbit `--agent`)

Seven findings; all actioned:

- `cli.py` exceeded 400 lines: move the confined-bump entry point into
  `lading/cli_bump.py`, keeping `cli.bump` as a one-line dispatch.
- ADR-018 repeated inline ADR links in the design doc: declined. The design
  document uses inline ADR cross-links for every ADR reference (ADR-011, 013,
  014, 016, 018), and the style guide permits inline links for references;
  converting only ADR-018 would make the document internally inconsistent.
- Test robustness: build the ancestor chain explicitly in the config-sources
  test, isolate the host ancestor chain in the trust integration test, and give
  the session recheck the same stubbed system probe.
- `_last_declared_override` re-read files: use the `document`/`digest` already
  carried on each `ConfigSource`.
- `RUSTUP_HOME`, proxy, and CA settings were stripped: preserve an allowlist of
  toolchain-location and TLS/proxy variables the child needs to reach the
  network, while still dropping registry tokens, wrappers, and Git config.

## Review round 3 (CodeRabbit `--agent`)

Actioned:

- Bound the configuration read before parsing (`load_source` size cap) so an
  oversized `config` file cannot exhaust memory during selection.
- `included_path` returns targets in declaration order, matching Cargo, while
  traversal keeps the existing/absent partition.
- Reject an include graph that exceeds an explicit depth or total-source limit
  with a `BumpPreflightError`, instead of hitting Python's recursion limit.
- Resolve the ambient home only when a selection includes that layer, so a bump
  with no resolvable home and no `CARGO_HOME` does not fail in `Path.home()`.
- Reject provenance changes in the freshness recheck: compare each fresh
  source's role and resolved destination with the recorded entry, so an
  ancestor symlink pointing at the approved file, or an approved symlink
  retargeted outside the workspace, is refused.
- The post-commit freshness refusal (a configuration file that became invalid
  after manifests were written) names the lockfile repair step.
- Session: set `TMP` and `TEMP` alongside `TMPDIR`; consider `TEMP`/`TMP` when
  choosing an external parent; split temporary-parent selection into
  `bump_cargo_temp` to keep the session module under 400 lines.
- Describe the ambient Cargo home as excluded, not refused, in the module,
  parameter and outside-workspace diagnostics.
- ADR-0012: add an `## Amendments` entry recording the ADR-0019 correction.

Declined with reason:

- Inline ADR-018 links in the design doc: the document uses inline ADR links
  throughout and the style guide permits inline links for references.
- The lockfile-destination overlap of the write-plan guard (unverified): the
  approved configuration cannot name a lockfile destination the plan writes,
  because the lockfile destinations are `Cargo.lock` files, which are never
  Cargo configuration sources. The trust decision governs configuration files,
  which the guard already covers. Offline registry-cache note: the users' guide
  already directs a workspace that relies on an ambient cache to refresh its
  lockfile separately or use `--no-rebuild-lockfiles`; the private home is the
  deliberate isolation boundary and is now documented as such.

## Review round 4 (CodeRabbit `--agent`)

Actioned:

- Store the canonical destination recorded at approval and compare the fresh
  source's current canonical against it, so an approved file swapped for a
  symlink to a byte-identical external file is refused, not accepted.
- Renumber the remaining prose references from ADR-0018 to ADR-0019.
- Describe the ambient Cargo home as excluded, not refused, in the plan.
- Constrain the unit trust cases and make the session PATH fixture
  `os.pathsep`-aware, so neither depends on the host's ancestor configuration
  or the platform path separator.

Declined with reason:

- Footnote conversion of the design doc's two ADR-019 inline links: the design
  document uses inline ADR links for every ADR reference, and the style guide
  permits inline links.

## Delivery ledger

- PR 459, base `a2f5b6b6` on `main`, ready, mergeable, `mergeStateStatus`
  CLEAN.
- Remote head `abee3bc0`: the marker-free empty commit that ran CI for the
  ledger checkpoint `9fe3d91a`, whose own push carried `[skip ci]`. All
  applicable hosted checks pass on it: `lint-test`, `build-dist`, CodeScene
  Code Health Review (6 gates, no advisory), Gecko.
- CodeRabbit's formal reviews cover heads up to `afbd51bf`. The pinned review of
  `abee3bc0` was running when this entry was written, after the queued
  `@coderabbitai resume` (`comenq` id `cb2f25c1`) posted at
  issuecomment-7743496977.
- Review threads: 23 total, 0 open. Every round's findings carry a disposition
  below, and every reply that asked for confirmation was answered.
- Merge gate: `lint-test` is the only required status check on `main`; there is
  no required-review rule. Only CodeRabbit's CHANGES_REQUESTED, from an older
  head, keeps the PR from an equilibrium merge.
- Two commits are held locally and deliberately unpushed, to batch with the next
  push rather than start two more CI and review cycles:
  - `7f3cb29f` names `CargoBindings` in the developers'-guide module map.
  - `cf88facf` splits the include grammar into
    `bump_cargo_config_includes`, bringing `bump_cargo_config_sources` back
    under the 400-line limit after this round's `Returns` addition took it to
    404. Gates re-run for it locally: `ruff` clean, `make typecheck`,
    `make lint`, `make check-fmt`, `make markdownlint`, and the affected unit
    suites; the full suite was running.
- The full local suite is otherwise green except one environmental artefact: a
  run that finished at 15:57 reported 19 failures in
  `tests/bdd/steps/test_common_steps.py` with `Shim template not found`, from a
  `.venv` rebuilt underneath it by an overlapping run; the same file passes
  90/90 in isolation.

## Review round 10 (review of `abee3bc0`)

One finding, valid, and it corrected a false claim rather than a style point:

- The migration guide said an authenticated registry with a reachable network
  "needs only its reviewed `credential-provider` configuration". Cargo's
  built-in `cargo:token` provider reads `$CARGO_HOME/credentials.toml` or a
  token environment variable; the confined bump strips every `CARGO_`-prefixed
  variable (`_DROPPED_PREFIXES` starts with `"CARGO_"`, so
  `CARGO_REGISTRY_TOKEN` never reaches the child) and its private `CARGO_HOME`
  has no `credentials.toml`. The configuration alone therefore cannot restore
  access for that provider. The section now names `cargo:token`, explains why
  it cannot work, and states the condition instead: the provider must obtain
  its credential from something the confined environment still has. Fixed in
  `1f3c2ecc`.

## Review round 9 (CodeScene advisory cleared by refactoring)

Actioned:

- `plan_lockfiles` took five arguments. Rather than suppress the advisory, the
  three Cargo bindings are now one `CargoBindings` record. They always travel
  together and describe one thing — the Cargo execution the plan is validated
  against — so the old signature let a caller pair one session's runner with
  another's environment, which is the disagreement the confinement work exists
  to prevent. `CargoLockfileRepository` already held the same trio. This PR
  introduced the fifth argument (the `trust` binding), so the finding is in
  scope. The ruff `too-many-arguments` ignore on the function is gone, the
  design note records the rationale, and the 41 call sites are rewritten,
  mostly in tests.
- The include-chain property asserted only that each path is unique and that
  `config.toml` comes last. A truncated chain, or one with its interior edges
  reversed, passed. It now builds the exact leaf-to-root expected sequence from
  `depth` and compares, which also covers completeness and every include edge.
  A mutation that appends the includer before its includes is caught.
- The v0.6.0 migration guide's offline recovery now says that committing source
  settings alone cannot supply dependencies that live only in the ambient
  cache: the private home never reads it. The section and the checklist direct
  the maintainer to vendor the crates and commit the `[source]` replacement.

## Review round 8 (thread reconciliation)

Actioned:

- `test_compose_base_options` was duplicated: two tests asserted the same
  `is True` over a flag and a default. Replaced by one parametrized table over a
  `_RebuildCase` record, covering flag-wins, unset-takes-default,
  explicit-false-wins, and both-false. The old pair would have passed even if
  the resolution made either input authoritative, so the table is a stronger
  test, not only a shorter one.
- `test_filter_path_keeps_no_empty_relative_or_checkout_entries` checked order
  with `list.index`, which returns the first match. For `/a:/b:/a` the
  positions were `[0, 1, 0]` and a correct result failed. Order is now checked
  by consuming input occurrences through a moving cursor, so a repeated entry
  is matched as often as it appears.
- v0.6.0 migration guide: the ambient-registry row moved from "Optional" to
  "Required if called", and the caption states that the obligation is required
  for a workspace that has the named configuration.
- `select_temp_parent`: corrected the stale comment claiming the fallback
  "may raise"; `_global_temp_root` converts a raising lookup into a
  `BumpPreflightError` with its cause.

Already fixed before the reply, so declined as no-change-needed:

- The codex P2 (lockfile destinations missing from the configuration overlap
  check): `_reject_config_targets` already appends `plan.lockfiles.lockfiles`
  and runs before `_commit_with_metrics`.
- The CodeRabbit temporary-parent ordering finding: explicit `TMPDIR`,
  `TEMP`/`TMP`, then the POSIX roots are tried in a loop that returns on the
  first eligible candidate; `_global_temp_root()` is reached only after that
  loop finds nothing.

## Review round 7 (hosted CodeRabbit, second re-review)

Actioned:

- `require_outside_workspace` now raises `BumpPreflightError` with the cause on
  a resolution failure instead of swallowing `OSError` into `False`.
- `_global_temp_root` propagates a raising global lookup as a
  `BumpPreflightError` rather than returning `None`.
- Every include declaration, including absent optionals, charges one shared
  cumulative traversal budget, so a file of absent optionals cannot escape the
  source bound.
- v0.6.0 migration guide: obligation column uses the allowed vocabulary, the
  intro routes a committed root config to section 1, and ambient-cache users to
  section 3.
- Added property tests for the include-graph invariants (ordering, uniqueness,
  depth rejection), the write-overlap gate, and a `load_source` size-bound
  boundary test.

Declined with reason:

- The Domain-Architecture "ports everywhere" refactor (inject an environment
  port into `bump.py`, a runner/tempdir factory into the session, a
  `session_binding()` hook on `LockfileRepository`, a source port for the
  probe, and drop every concrete import). This repository deliberately composes
  at the command boundary with concrete, injectable callables — see `publish`,
  `cli_runner`, and `bump_cargo_session`'s `base_runner` parameter and this
  design's `SystemConfigProbe` seam. The trust decision already takes an
  injectable `system_probe`; the session takes an injectable `base_runner` and
  environment; the probe reads through a narrow, testable surface. Turning
  every one of those into a nominal port would add indirection the surrounding
  code does not use, and the CLI is already the adaptive edge that supplies
  `os.environ` and the selected runner. The `environ`/ambient-override reads
  are captured at that edge (`cli_bump`, `plan_lockfiles`) rather than deep in
  the units.

## Review round 6 (local `coderabbit review --agent`)

Actioned:

- Replace the bare `credential-process` references with Cargo's current
  `credential-provider` name across code, docs and ADRs.
- Bound the configuration read on the *opened handle*, not a preceding
  `stat`, so a file swapped after the check cannot be read past the limit.
- Validate the include target's `Path.suffix` and non-empty stem, so a file
  literally named `.toml` is rejected as Cargo does.
- Charge every declared include entry, including absent optionals, to the
  source bound before probing.
- Try explicit `TMPDIR`/`TEMP`/`TMP` and POSIX roots before querying the
  process-global temporary directory, and guard that query.
- Replace the module function-address doctests with real usage examples.
- Property tests: prefix-biased key generation, unique PATH entries, a
  `Path`-based containment check, and the filesystem deadline opt-out.
- Guard the session, gating, and config trust helpers against host ancestor
  configuration; fix the config test's include overwrite and add a
  last-declaration case.
- Migration guide: conditional impact table, separate `/etc` remedy.

Accepted with reason (not changed):

- A trust failure raised by the final `require_fresh_trust` after the commit
  does not enumerate the written files. `_drift_message` already states the
  manifests may carry the target version and names the lockfile repair step,
  and AGENTS.md documents that the bump does not roll back executed writes.

## Review round 5 (hosted CodeRabbit, CHANGES_REQUESTED)

Actioned:

- `CargoLockfileRepository`: reject `environ` without `runner` at construction
  and document the rule, so validation and the guarded Cargo invocations use
  one environment.
- Capture the ambient `CARGO_RESOLVER_LOCKFILE_PATH` at the session edge and
  check it from the repository, removing the `os.environ` read from
  `_reject_env_override`.
- Make `select_temp_parent` take an explicit environ mapping instead of reading
  `os.environ`.
- Correct the `environ` docstring on `establish_cargo_trust` (the decision does
  not read it under `resolve_home=False`).
- Distinguish the excluded ambient Cargo home from a refused ancestor in the
  users' guide, ADR-0019 and the design note.
- Use Oxford `recognizes` in `bump_cargo_wiring`.
- Move the ADR-0012 2026-12-15 amendment after the 2026-11-27 entries.
- Add unit tests for the wiring, gating, temp selection, override-with-trust,
  and `examine_or_none` paths; add Hypothesis properties for `filter_path`,
  `build_cargo_environment`, and include-graph bounds.
- Add the developers'-guide module ownership and test-lane sections, a
  v0-6-0 migration guide, and a CHANGELOG entry.

## CodeScene disposition

CodeScene's hard gates — "Prevent hotspot decline" and "New code is healthy" —
pass after splitting the Large/Complex methods. One advisory rule remains:
"Excess Number of Function Arguments" on `plan_lockfiles`, which carries five
(cohesive, star-only) parameters. It already holds a documented ruff
`too-many-arguments` ignore for the same reason: the three Cargo bindings
(`runner`, `environ`, `trust`) are the function's own inputs and 41 call sites
pass them by keyword. Bundling them into a record purely to satisfy an advisory
metric would churn those 41 sites and add indirection without removing logic,
so the advisory is accepted rather than suppressed in the web UI. CodeScene is
not a required status check here; `lint-test` is.

## Lessons

- `tempfile.TemporaryDirectory` cleanup lists through an `os.scandir` file
  descriptor on Python 3.15, so a test that monkeypatches `os.scandir` to raise
  for a path must pass descriptor calls through. The session also uses
  `ignore_cleanup_errors=True` so cleanup cannot mask the bump's real outcome.
- The lockfile override check reads `CARGO_RESOLVER_LOCKFILE_PATH` from both the
  supplied environment mapping and the ambient environment: a session-bound
  repository passes its stripped mapping, so the ambient read is what still
  rejects an operator's override.
- The Cargo home ranks *lowest* in Cargo's merge order, not highest. The source
  selection walks from the Cargo home through the ancestors to the workspace
  root, so a caller that keeps the last assignment observes the effective value.
- A property that asserts only "unique" plus "the probed file is last" does not
  test ordering. Restate it as an exact expected sequence built from the
  generated shape; then a mutation that reverses an interior edge fails.
  Confirm a new property catches its target mutant before trusting it.
- Changing a function's signature is the right moment to check whether its
  parameters are a data clump. Three parameters that always travel together and
  together mean one thing should be one record, and a metric flagging the count
  is pointing at that, not asking for a suppression.

[^issue]: <https://github.com/leynos/lading/issues/438>
[^lody]: <https://lody.ai/leynos/sessions/f3256980-0d43-4040-b66a-8e85045de319>
