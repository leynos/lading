# Documentation contents

This index lists the long-lived documentation for `lading`. Start here when
looking for project guidance, then follow the link that matches the task.

## Index

- [Documentation contents](contents.md) - this index of the repository's
  documentation set.
- [Agent instructions](../AGENTS.md) - contributor operating rules, quality
  gates, and repository-specific development guidance.
- [User guide](users-guide.md) - command-line usage, `lading.toml`
  configuration, and user-facing workflows.
- [Developer guide](developers-guide.md) - maintainer workflows, internal APIs,
  testing patterns, and implementation notes.
- [Repository layout](repository-layout.md) - responsibilities and conventions
  for the main directories and files in the repository.
- [Lading design](lading-design.md) - architecture, goals, constraints, and
  design rationale for the crate management tool.
- [Release candidates and trusted publishing](release-candidates-design.md) -
  proposed retained-archive contract, registry reconciliation, and shared
  GitHub release boundaries for roadmap phase 6.
- [Roadmap](roadmap.md) - phased delivery plan and tracked implementation
  tasks.
- [Cuprum beta assessment](cuprum-v0-2-0-beta1-adoption-assessment.md) -
  phase 5 compatibility, migration workarounds, remaining upstream features,
  and the beta2 follow-up: it retires the environment shim, and records a
  broken-pipe policy whose text facade is still to be built in 5.2, with
  `BEST_EFFORT` as that future facade's guard.
- [Cuprum v0.2.0-beta3 adoption postmortem](postmortems/cuprum-v0-2-0-beta3-adoption.md)
  - the completed phase 5 adoption on `cuprum==0.2.0b3`: before-and-after
    performance, documentation gaps, API flexibility and ergonomics, and the
    upstream findings filed as cuprum issues.

## Migration guides

- [Migrate to lading 0.3.0](v0-3-0-migration-guide.md) -
  explains lockfile discovery, configuration fallback, and regeneration before
  publishing.
- [Migrate to lading 0.5.0](v0-5-0-migration-guide.md) - explains the optional
  documentation exclusions and the per-fence `no-bump` marker added in 0.5.0.
- [Migrate to lading 0.6.0](v0-6-0-migration-guide.md) - explains the default
  refusal of untrusted Cargo configuration, the
  `--trust-workspace-cargo-config` opt-in, and how to review or relocate
  workspace, ancestor, and system configuration.

## Execution plans

Execution plans are living delivery documents under `execplans/`, one per
branch, recording the plan, progress, decisions, and retrospective for a change.

- [Document candidates and phase 6](execplans/docs-candidates-trusted-publishing-phase-6.md)
  - documentation delivery plan for the proposed candidate design, decision
  record, and roadmap extension; runtime implementation remains future work.
- [Forbid a dirty tree during live publish](execplans/live-publish-forbid-dirty.md)
  - living plan for the mode-dependent working-tree guard, its explicit
  opt-out, and the live-mode warning (issue #378).
- [Regenerate discovered nested lockfiles][execplan-regenerate-lockfiles] -
  completed plan for discovery-driven lockfile regeneration in the bump command.
- [Report member lockfiles Cargo bypasses][execplan-issue-451] - delivered
  plan for naming a tracked member `Cargo.lock` that Cargo does not regenerate,
  without changing which lockfiles Cargo writes.
- [Bump confinement preflight](execplans/bump-confinement-preflight.md) -
  delivered plan for confining every bump write target and validating the
  complete write plan before mutation.
- [Confine the Cargo configuration a bump may
  load](execplans/issue-438-bump-confine-the-cargo-configuration-a-release-may-load.md)
  - delivered plan for the Cargo configuration trust boundary, the isolated
    Cargo session, and the refusal-before-launch evidence (issue 438).
- [Documentation dependency tables in bump][execplan-issue-370] - delivered plan
  for rewriting `[workspace.*]` and `[target.<spec>.*]` dependency tables in
  documentation fences; the target tables are documentation-only, while the
  workspace tables match the manifest pass.
- [Report references the documentation pass leaves
  behind](execplans/issue-452-bump-report-version-references-the-documentation-pass-leaves-behind.md)
  - plan for the previous-version advisory, the marker acknowledgement, and the
  stage disclosure added for issue #452.
- [Bump documentation dependency identity](execplans/issue-369-bump-documentation-pass-matches-dependency-keys-not-packages-so-renamed-dependencies-are-missed-or-misfire.md)
  - delivered plan for identifying documented dependencies by their `package`
  field rather than their key during a bump.
- [Live publish credential pre-check](execplans/issue-376-publish-live-check-registry-credentials-before-the-pre-flight-and-say-where-cargo-looked.md)
  - plan for resolving Cargo registry credentials before the live publish
  pre-flight, reporting the source and effective `CARGO_HOME`, and hinting
  after a late missing-token failure.
- [Show documentation rewrite diffs for `lading bump`
  dry runs][execplan-bump-documentation-diff] - delivered plan for the opt-in
  `--diff` flag that closes issue #373.

- [Record adapter compatibility policy](execplans/5-1-5-record-adapter-compatibility-policy.md)
  - completed plan for roadmap 5.1.5, recording the cuprum beta2 adapter
  policy; the 5.2 implementation remains out of scope.
- [Documentation exclusions and fence opt-out](execplans/issue-372-bump-allow-excluding-documentation-files-and-individual-fences.md)
  - delivered plan for subtracting excluded documentation files after glob
  expansion and preserving fences marked `no-bump`.

## Decision records

- [ADR-003: Use multi-stage Python linting][adr-003] - accepted linting policy
  for Ruff, Interrogate, Pylint, df12 house rules, snapshot redaction, and
  Skylos dead-code detection.
- [ADR-004: In-process metrics accumulator flushed at exit][adr-004] - accepted
  design for the `lading.utils.metrics` backend and metric contracts.
- [ADR-005: Draft-then-publish releases with a standalone wheel
  uploader][adr-005] - original GitHub-only publication design, with a dated
  addendum linking to the current process in ADR-009.
- [ADR-006: Align cuprum selection across dependency paths][adr-006] - accepted
  policy for pinning, locking, and bumping cuprum on both the repository and
  the standalone script path.
- [ADR-007: Emit bounded per-event relay observability logs][adr-007] - accepted
  contract for privacy-safe subprocess relay decision events.
- [ADR-008: Adopt the shared CV-005 contract library][adr-008] - accepted
  decision to run the pinned shared checker instead of local copies.
- [ADR-009: Publish Python distributions to PyPI first][adr-009] - accepted
  decision for PyPI Trusted Publishing, idempotent filename checks, and the
  GitHub Release as a second target.
- [ADR-010: Adopt the nose duplication gate][adr-010] - accepted design for the
  blocking code-duplication gate, its scan scope, and the adjudication of
  intentional parallels.
- [ADR-011: Preserve the CLI result and diagnostic-stream boundary under
  Cyclopts 4][adr-011] - accepted policy for raw command results, stdout
  summaries, stderr diagnostics, exit-code mapping, and the dependency floor.
- [ADR-012: Confine every bump write target and validate the complete plan
  before mutation][adr-012] - accepted policy for canonical-root lexical
  checks, component-wise confinement, read-only `--no-deps` discovery, and
  prepare-then-commit.
- [ADR-013: Check live publish registry credentials before the
  pre-flight][adr-013] - accepted policy for the pure credential resolver,
  provider deferral, conservative failure, bounded metric labels, and the
  staging-parent and relative-`CARGO_HOME` limitations.
- [ADR-014: Show documentation rewrite diffs during bump dry
  runs][adr-014] - accepted design for the opt-in `--diff` flag, exact
  documentation previews, deterministic rendering, and the deferred JSON format.
- [ADR-015: Preserve the command runner contract in the cuprum
  adapter][adr-015] - accepted policy for the tuple and failure boundary, exact
  environment replacement, exact-executable authorization, and text-first relay
  behind `CommandRunner`.
- [ADR-016: Verify archives against caller-supplied digests before
  upload][adr-016] - accepted design for `lading publish --expect-digests`:
  validation before staging, three comparison points, locked builds, and the
  crates.io-only scope.
- [ADR-021: Record expected digests through publish staging][adr-021] -
  accepted design for `lading publish --record-digests`.
- [ADR-017: Publish retained release candidates][adr-017] - accepted boundary
  for exact archive publication in Lading, shared GitHub orchestration, and
  caller-owned release authority; amended 2026-12-26 with the tiered Cargo
  floor.
- [ADR-018: Report documentation references the bump pass leaves
  behind][adr-018] - proposed advisory for previous-version references outside
  the rewritten fences, the marker acknowledgement, and the stage disclosure in
  the no-change message.
- [ADR-019: Confine the Cargo configuration a bump may
  load][adr-019] - accepted trust boundary for bump-owned Cargo invocations:
  confinement by default, explicit non-self-granted consent for a reviewed
  workspace configuration, and one isolated Cargo session.

## Reference documents

- [Documentation style guide](documentation-style-guide.md) - writing,
  formatting, and naming conventions for project documentation.
- [Cyclopts 3.24.0 and 4.25.3 comparison](cyclopts-4-version-comparison.md) -
  fixed-base evidence and the reproduction recipe for the dependency boundary
  recorded in ADR-011.
- [Scripting standards](scripting-standards.md) - conventions for robust helper
  scripts, secure command execution, and command mocking.
- [cmd-mox usage guide](cmd-mox-usage-guide.md) - testing guidance for command
  spies, fixtures, and process-boundary assertions.
- [cuprum users' guide](cuprum-users-guide.md) - vendored reference copy of
  the `cuprum` 0.2.0-beta3 guide to catalogues, program allowlists, execution
  scopes, output options, and hooks.
- [cuprum 0.2.0 migration guide](cuprum-v0-2-0-migration-guide.md) - vendored
  reference copy of the `cuprum` 0.2.0-beta3 guide to the API changes from
  0.1.x, including `ScopeConfig` and `RunOutputOptions`.
- [Lading 0.4.0 migration guide](v0-4-0-migration-guide.md) - the interpreter
  floor moving to CPython 3.14, PyPI publication, the command-line stream
  boundary, and how to upgrade or defer.
- [Complexity antipatterns and refactoring
  strategies](complexity-antipatterns-and-refactoring-strategies.md) -
  reference on cyclomatic and cognitive complexity metrics, the bumpy road
  antipattern, and refactoring techniques that reduce cognitive load.

[adr-003]: adrs/adr-0003-three-tier-python-linting.md
[adr-004]: adrs/adr-0004-in-process-metrics-backend.md
[adr-005]: adrs/adr-0005-release-wheel-publication.md
[adr-006]: adrs/adr-0006-align-cuprum-selection-across-dependency-paths.md
[adr-007]: adrs/adr-0007-relay-observability-events.md
[adr-008]: adrs/adr-0008-adopt-the-shared-cv005-contract-library.md
[adr-009]: adrs/adr-0009-pypi-first-distribution-publication.md
[adr-010]: adrs/adr-0010-adopt-nose-duplication-gate.md
[adr-011]: adrs/adr-0011-cyclopts-4-cli-result-and-diagnostic-boundary.md
[adr-012]: adrs/adr-0012-confine-bump-write-targets.md

[adr-013]: adrs/adr-0013-check-live-publish-registry-credentials.md
[adr-014]: adrs/adr-0014-show-documentation-rewrite-diffs.md
[execplan-bump-documentation-diff]: execplans/issue-373-bump-show-what-dry-run-would-change-in-documentation-not-just-which-files.md
[adr-015]: adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md
[adr-016]: adrs/adr-0016-verify-archives-against-expected-digests.md
[adr-017]: adrs/adr-0017-publish-retained-release-candidates.md
[adr-018]: adrs/adr-0018-report-documentation-references-left-behind.md
[adr-019]: adrs/adr-0019-confine-the-cargo-configuration-a-bump-may-load.md
[adr-021]: adrs/adr-0021-record-digests-through-publish-staging.md
[execplan-regenerate-lockfiles]: execplans/regenerate-lockfiles.md
[execplan-issue-370]: execplans/issue-370-bump-documentation-pass-skips-workspace-dependencies-and-target-specific-dependency-tables.md
[execplan-issue-451]: execplans/issue-451-bump-a-tracked-lockfile-beside-a-workspace-member-is-discovered-then-silently-left-stale.md
