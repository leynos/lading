# Lading roadmap

This roadmap tracks delivery against the [Lading design](lading-design.md), the
proposed [release candidate design](release-candidates-design.md), and the
[architecture decision records](adrs/). Phases 1–5 retain their existing scope
and completion history. Phase 6 translates the candidate design into
review-sized implementation and adoption tasks.

The Goals, Ideas, Steps, Tasks (GIST) structure treats a phase as a testable
idea, a step as a workstream that answers a delivery question, and a task as a
measurable execution unit. Dependencies describe build order; the roadmap makes
no date commitments. Unchecked tasks describe proposed work, not capabilities
available in the current release.

## 1. Foundation and Core Abstraction

**Objective:** Establish the foundational structure of the `lading` tool,
including the CLI, configuration management, and workspace discovery. This
phase decouples the logic from the old repository-specific scripts and creates
a solid base for the new, generalized functionality.

______________________________________________________________________

### 1.1. Project Scaffolding and CLI Structure

**Description:** Create the new Python project structure for `lading` and
implement the basic command-line interface using `cyclopts`.

- [x] 1.1.1. Initialize the new project.
  - **Outcome:** A new Python package named `lading` is created with a
    `pyproject.toml` file.
  - **Completion Criteria:** The project is configured with `uv`, `ruff`, and
    `pytest`. The directory structure matches the one outlined in the design
    document.
- [x] 1.1.2. Implement the `lading` CLI shell.
  - **Outcome:** A `cyclopts`-based CLI application is implemented with `bump`
    and `publish` subcommands.
  - **Completion Criteria:** The CLI runs and correctly dispatches to
    placeholder functions for each subcommand. It accepts the global
    `--workspace-root` option.
- [x] 1.1.3. Implement configuration loading.
  - **Outcome:** The tool can locate and parse a `lading.toml` file from the
    workspace root.
  - **Completion Criteria:** A Pydantic or dataclass model for `lading.toml` is
    defined. The CLI successfully loads and validates the configuration file,
    making its values accessible to the application.

______________________________________________________________________

### 1.2. Workspace Discovery and Modelling

**Description:** Implement the core logic for inspecting a Rust workspace using
`cargo metadata`.

- [x] 1.2.1. Implement the `cargo metadata` wrapper.
  - **Outcome:** A Python function exists that executes
    `cargo metadata --format-version 1` as a subprocess and captures its JSON
    output.
  - **Completion Criteria:** The function correctly handles command execution
    errors and returns the parsed JSON data. It is covered by unit tests using
    a mocked subprocess.
- [x] 1.2.2. Develop the workspace data model.
  - **Outcome:** A set of `msgspec.Struct` models represents the workspace
    graph, including crates, dependencies, and manifest paths.
  - **Completion Criteria:** The models can be successfully instantiated from
    the JSON output of `cargo metadata` for a representative test workspace.
- [x] 1.2.3. Integrate discovery into the CLI.
  - **Outcome:** The `lading` CLI builds the workspace model upon invocation.
  - **Completion Criteria:** Both `bump` and `publish` commands have access to
    the complete, populated workspace model.

## 2. `lading bump` Subcommand Implementation

**Objective:** Deliver a fully functional, configuration-driven `bump` command
that correctly propagates version changes across all relevant files in a
generic Rust workspace.

______________________________________________________________________

### 2.1. Version Propagation in `Cargo.toml`

**Description:** Implement the core logic for updating version numbers in the
workspace and member crate manifests.

- [x] 2.1.1. Update workspace and member versions.
  - **Outcome:** The `bump` command can modify the `version` field in the main
    `Cargo.toml` and all member `Cargo.toml` files.
  - **Completion Criteria:** An integration test confirms that running
    `lading bump 1.2.3` on a fixture workspace results in all `package.version`
    fields being updated to `1.2.3`.
- [x] 2.1.2. Update internal dependency versions.
  - **Outcome:** The command updates the version specifiers for all
    dependencies that are internal to the workspace.
  - **Completion Criteria:** An integration test verifies that
    `[dependencies]`, `[dev-dependencies]`, and `[build-dependencies]` sections
    are correctly updated to point to the new workspace version, preserving
    operators like `^` or `~`.
- [x] 2.1.3. Implement `--dry-run` mode for bumping.
  - **Outcome:** The `--dry-run` flag prevents any file modifications and
    instead prints a summary of intended changes. Tracked `Cargo.lock` files
    are refreshed after manifest rewrites in live mode; in dry-run mode they
    are reported but not modified (closes `#61`).
    Configurable lockfile rebuild (closes `#65`): `lading bump` regenerates
    `Cargo.lock` files for the workspace root and any `lockfile_manifests`
    listed in `lading.toml` by default; regeneration is suppressed by setting
    `rebuild_lockfiles = false` in configuration or passing
    `--no-rebuild-lockfiles` on the command line.
  - **Completion Criteria:** Running `lading bump 1.2.3 --dry-run` produces a
    report of all files that would be changed, and a subsequent check confirms
    no files were actually modified.

______________________________________________________________________

### 2.2. Documentation and README Synchronization

**Description:** Implement the logic for updating documentation files and
handling workspace READMEs.

- [x] 2.2.1. Implement configurable documentation updates.
  - **Outcome:** The `bump` command updates version numbers within TOML code
    fences in documentation files, using new configuration introduced alongside
    this feature.
  - **Completion Criteria:** A test case with a fixture workspace containing a
    `README.md` with a TOML snippet confirms the version inside the snippet is
    correctly updated.
- [x] 2.2.2. Rewrite Cargo install commands in documentation (closes `#371`).
  - **Outcome:** When `bump.documentation.command_languages` lists fence
    languages, `lading bump` rewrites `<crate>@<version>`, `--version
    <version>`, and `--vers <version>` in `cargo add`, `cargo install`, and
    `cargo binstall` commands for bumped, non-excluded crates. TOML fences keep
    being scanned, and dry-run reporting and the `(documentation)` suffix are
    unchanged.
  - **Completion Criteria:** Unit, `bump.run`, and subprocess CLI scenarios
    prove exact command rewrites, untouched excluded and non-target commands,
    idempotence, dry-run reporting without writes, and configuration
    validation errors.
- [x] 2.2.3. Allow excluding documentation files and individual fences (closes
  `#372`).
  - **Outcome:** `[bump.documentation].exclude` subtracts globbed files from
    the documentation pass after inclusion, and a
    `<!-- lading: no-bump -->` comment before a TOML fence keeps that fence's
    source text out of the rewrite.
  - **Completion Criteria:** CLI scenarios prove that an excluded migration
    guide is left alone while selected documents are rewritten, and that a
    protected fence survives beside a rewritten fence in both live and dry-run
    runs.
- [x] 2.2.4. Report documentation references the pass leaves behind (closes
  `#452`).
  - **Outcome:** After the documentation pass, `lading bump` lists the
    surviving references to the previous version as `path:line`, in live and
    dry runs, honouring the `<!-- lading: no-bump -->` marker per line and per
    protected fence. The no-diff sentence names what was checked and how many
    files it covered, and a same-version re-run states whether the
    documentation and lockfile stages ran.
  - **Completion Criteria:** Unit, property, `bump.run`, and subprocess CLI
    scenarios prove the match boundaries, the exemption rules, the rendered
    advisory, the reworded no-diff sentence, and the stage disclosure, with the
    rewrite, preflight, previews, and lockfile behaviour unchanged.
- [x] 2.2.5. Implement workspace README handling.
  - **Outcome:** The `bump` command copies the workspace `README.md` to member
    crates that have `package.readme.workspace = true` set, rewriting relative
    Markdown links for the crate directory.
  - **Completion Criteria:** End-to-end tests verify that bump creates adopted
    crate README files before publish runs.

______________________________________________________________________

### 2.3. Confinement Preflight

**Description:** Validate every write target before the first mutation and
confine the whole operation to the canonical workspace root.

- [x] 2.3.1. Confine every bump write target (closes `#409`).
  - **Outcome:** `lading bump` validates member and exclusion patterns
    lexically, walks every path component with `lstat` before resolving it,
    rejects symlinks, junctions, dangling links, aliases, and non-regular
    targets, and proves canonical containment. Discovery uses
    `cargo metadata --no-deps`, and the complete manifest, documentation,
    README, and lockfile plan is validated before the first write.
  - **Completion Criteria:** Command-level tests reject unsafe members,
    escaping and symlinked documentation, symlinked README destinations, and
    invalid lockfile manifests with exit status 1 while workspace and external
    sentinel snapshots remain unchanged; a real-Cargo lane proves discovery
    leaves missing and stale lockfiles untouched.

## 3. `lading publish` Subcommand Implementation

**Objective:** Deliver a robust `publish` command that safely and correctly
publishes workspace crates in the right order, with comprehensive pre-flight
checks.

______________________________________________________________________

### 3.1. Publication Planning and Pre-flight Checks

**Description:** Implement the logic to determine which crates to publish, in
what order, and to validate the workspace state before any publication actions
occur.

- [x] 3.1.1. Determine publishable crates.
  - **Outcome:** The `publish` command can identify all publishable crates from
    the workspace model.
  - **Completion Criteria:** The logic correctly filters out crates with
    `publish = false` and those listed in the `publish.exclude` configuration.
- [x] 3.1.2. Implement topological sort for publish order.
  - **Outcome:** The command can generate a valid publication order based on
    the workspace dependency graph.
  - **Completion Criteria:** The implementation correctly sorts a test case
    with a multi-level dependency chain and correctly reports an error for a
    workspace with a dependency cycle. The explicit `publish.order`
    configuration is also honoured when present.
- [x] 3.1.3. Implement pre-publish checks.
  - **Outcome:** The command executes `cargo check` and `cargo test` against the
    workspace, and applies the resolved working-tree policy before the
    pre-flight.
  - **Completion Criteria:** A test confirms that the publish command fails if
    either of the pre-flight checks fails. A live publish forbids a dirty
    working tree by default, fails before the pre-flight, and lists the dirty
    paths; a dry run allows one. Explicit `--forbid-dirty` and
    `--no-forbid-dirty` override the mode default, and the live opt-out logs a
    WARNING (closes `#378`).
    - Tracked `Cargo.lock` files are validated for freshness under `--locked`
      before the `cargo check`/`cargo test` pre-flight; stale lockfiles surface
      an actionable `cargo generate-lockfile` repair command (closes `#61`).

______________________________________________________________________

### 3.2. Crate Packaging and Publication

**Description:** Implement the final steps of packaging each crate and
interacting with the `cargo publish` command.

- [x] 3.2.1. Implement configurable patch stripping.
  - **Outcome:** The command correctly modifies the workspace `Cargo.toml` in
    the temporary clone according to the `publish.strip_patches` strategy
    (`all`, `per-crate`, or `false`).
  - **Completion Criteria:** Unit tests verify that the manifest is correctly
    manipulated for each of the three strategies.
- [x] 3.2.2. Implement the crate packaging loop.
  - **Outcome:** The command iterates through the publish list, executing
    `cargo package` for each crate.
  - **Completion Criteria:** A dry-run test confirms that `cargo package` is
    called for each publishable crate in the correct order.
- [x] 3.2.3. Implement `cargo publish` execution.
  - **Outcome:** The command executes `cargo publish` for each crate,
    supporting both batched dry-run mode and interleaved per-crate live mode
    for internal dependency release trains (closes `#59`). The
    `--allow-unpublished-workspace-deps` dry-run-only flag (closes `#60`)
    downgrades index-lookup failures for in-plan workspace dependencies to
    warnings, enabling CI dry-run workflows on multi-crate release trains.
    Issue `#89` tightens this dry-run path so the downgrade applies only when
    the missing dependency is projected to have been published earlier in the
    current publish order, and makes that behaviour the dry-run CLI default
    with an explicit opt-out flag.
  - **Completion Criteria:** A dry-run test verifies that
    `cargo publish --dry-run` is called correctly. The logic gracefully handles
    and logs when a crate version is already published, then continues to the
    next crate.

## 4. Stabilization and Documentation

**Objective:** Ensure the `lading` tool is robust, well-tested, and has clear
documentation for end-users.

______________________________________________________________________

### 4.1. Testing and Quality Assurance

**Description:** Finalize the test suite, focusing on edge cases and end-to-end
behaviours.

- [x] 4.1.1. Achieve high test coverage.
  - **Outcome:** The entire `lading` codebase has a high level of unit and
    integration test coverage.
  - **Completion Criteria:** Code coverage reports show over 90% line coverage
    for all new modules.
- [x] 4.1.2. Create an end-to-end test suite.
  - **Outcome:** A suite of tests exists that covers the full user workflow in
    a temporary Git repository.
  - **Completion Criteria:** At least one end-to-end test exists for `bump` and
    one for `publish --dry-run` that validates the full sequence of operations
    on a non-trivial fixture workspace.
- [x] 4.1.3. Stop double-logging external command invocations (`#104`).
  - **Outcome:** `subprocess_runner` emits exactly one INFO-level invocation
    log per external command; the redundant DEBUG spawn log is removed.
  - **Completion Criteria:** Regression tests in
    `tests/unit/test_subprocess_runner_logging.py` assert a single INFO record
    and the absence of any "Spawning subprocess:" record.

______________________________________________________________________

### 4.2. User Documentation and Release

**Description:** Prepare user-facing documentation and package the tool for
distribution.

- [x] 4.2.1. Write the user guide.
  - **Outcome:** A comprehensive `README.md` or set of documentation files
    exists for the `lading` project.
  - **Completion Criteria:** The documentation includes an installation guide,
    a tutorial, and a complete reference for the `lading.toml` configuration
    file.
- [x] 4.2.2. Package for PyPI.
  - **Outcome:** The `lading` tool is packaged as a standard Python wheel.
  - **Completion Criteria:** The `pyproject.toml` is fully configured for
    building a distributable package, and a successful build can be triggered.

## 5. Command execution modernization

Idea (re-architecting): one cuprum execution adapter behind `CommandRunner` can
remove lading-owned subprocess and plumbum execution while preserving command
results, real-time relay, domain errors, and cmd-mox isolation.

The [beta adoption assessment](cuprum-v0-2-0-beta1-adoption-assessment.md)
defines the compatibility requirements and acceptance gates. 5.1.4 has since
selected and validated the published beta on both dependency paths and migrated
the release uploader, so the selected artefact runs on a release path and both
of its distribution wheels were smoke-tested against `0.2.0b1`. The pin has
since moved to `0.2.0b2`, which the recorded wheel smoke does not cover; the
5.1.5 policy measurements do cover `0.2.0b2`, but they are probes, not a wheel
smoke. That evidence is bounded: it does not certify the production command
migration, cross-platform behaviour, or a final cuprum 0.2.0 release, none of
which has been performed. The production migration below remains open: the
catalogue, the pathlib conversion, the source-level assessment, and the
uploader are complete, and every other execution migration task is not.

Scope includes the production runner and every caller, real cmd-mox
passthrough, six test files importing `subprocess`, two plumbum test helpers,
and the existing cuprum release uploader. Dependency-internal subprocess use
and the cargo shim's `os.execvp` process replacement are outside this phase.
General-purpose upstream extensions are tracked separately in
[assessment §6.7](cuprum-v0-2-0-beta1-adoption-assessment.md#67-upstream-tracking-after-issue-and-roadmap-reconciliation);
they are not mandatory additions to the final 0.2.0 surface or prerequisites
when the documented compatibility shims preserve the required behaviour.

### 5.1. Establish the beta contract and dependency boundary

This step settles whether the actual beta and the existing command catalogue
can support one adapter. It fixes known API incompatibilities before changing
production execution. See the assessment §§1-3 and §7.

- [x] 5.1.1. Define the lading programme catalogue.
  - `lading/utils/commands.py` registers `cargo`, `git`, and `sccache` in
    `LADING_CATALOGUE`; enforcement is not yet wired into the production runner.
- [x] 5.1.2. Normalize workspace paths with `pathlib`.
  - `lading/utils/path.py` no longer depends on `plumbum.local.path()`.
- [x] 5.1.3. Record source-level beta compatibility and streaming evidence.
  - The assessment records live capture/relay probes, environment and
    broken-pipe differences, API incompatibilities, and upstream PR coverage.
    This completes the streaming evaluation, not the adapter implementation.
  - Remaining upstream gaps have deduplicated issue links in assessment §6.7;
    completed and already-planned capabilities were not filed again.
- [x] 5.1.4. Select and validate the published beta for both dependency paths.
  - Replaced the cuprum 0.1.0 lock with an explicit beta selection in
    `pyproject.toml` and `uv.lock`, and aligned the inline dependency metadata
    in `scripts/upload_release_wheels.py`; each path carries its own lockfile.
  - The pin has since moved to `cuprum==0.2.0b2` on both paths, which resolved
    the 0.2.0-beta1 environment-replacement and broken-pipe blockers natively;
    `tests/unit/test_cuprum_policies.py` pins the environment mode and
    `tests/unit/test_cuprum_echo_policies.py` the broken-pipe policy.
  - Moved the uploader's cuprum boundary into `scripts/release_gh.py`, which
    uses `scoped(catalogue=…)`, `sh.make(program, catalogue=…)`, and
    `run_sync(output=RunOutputOptions(capture=True))`, replacing the removed
    flat keyword forms.
  - Success met: the installed beta works through repository and standalone
    script execution with a stub `gh`, and no GitHub release was published by
    validation. Evidence: the distribution smoke in the plan's `Artefacts and
    notes` ran both the native and pure-Python wheels; the selection policy is
    [ADR-006](adrs/adr-0006-align-cuprum-selection-across-dependency-paths.md).
  - Consequence: no final lading 0.x release until the pin moves to cuprum
    0.2.0 final (D8, and #286 for the release process).
- [x] 5.1.5. Record the adapter compatibility policy in the design document.
  - Preserve the existing `CommandRunner` tuple and exception contracts;
    separate catalogue rejection from actual spawn `OSError`.
  - Specify environment inheritance versus exact replacement, validated
    executable-path registration, and text-first relay compatibility without
    exposing a bypassing raw buffer.
  - beta2 changes two inputs to this decision: exact replacement is
    `EnvMode.REPLACE`, which replaces the beta1 plan's `os.execve` bootstrap,
    so no environment shim is needed. For relay, `BrokenPipePolicy.BEST_EFFORT`
    is a *secondary guard*, not a replacement for the text facade that 5.2.2
    requires: the facade absorbs `BrokenPipeError`, keeps the encoding
    fallback and emits the existing relay events, and `BEST_EFFORT` only
    ensures a failure escaping the facade cannot abort the run. §7.5 and §7.6.4
    of the design document record both.
  - Success met: the policy is recorded in
    [design §7.6](lading-design.md#76-adapter-compatibility-policy-step-515)
    as requirements R1 to R5, and the decision itself, with the rejected
    overlay, global-mutation, and exec-shim alternatives, is
    [ADR-015](adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md).
    No global `os.environ` mutation and no retained subprocess backend are
    required. Evidence: measurement of `0.2.0b2` is recorded in
    [assessment §9](cuprum-v0-2-0-beta1-adoption-assessment.md#9-addendum-adapter-policy-measurements-against-020b2);
    maintainer guidance is in the
    [developers' guide](developers-guide.md#the-cuprum-adapter-contract).
  - This is a policy record only. The adapter, the executable-path
    registration, and the relay facade are 5.2; nothing here is certified as
    implemented or as cross-platform behaviour.

### 5.2. Route production and passthrough through one adapter

This step proves that the cuprum boundary preserves the current execution
contract across metadata, publishing, lockfiles, and compiler-cache queries. It
reuses the existing runner protocol and relay policy. See the assessment §§3-4
and §7.

- [x] 5.2.1. Replace the concrete production subprocess backend with cuprum.
  - Requires 5.1.4 and 5.1.5.
  - Replace `lading/runtime/subprocess_runner.py` spawning behind
    `CommandRunner`; use the explicit catalogue plus scoped allowlist and
    preserve positional argument vectors and `(exit_code, stdout, stderr)`.
  - Retain C-locale normalization, cwd, input handling, and exact environment
    omission where requested; validate configured sccache and resolved paths.
  - Success: non-zero exits remain data, spawn failures remain
    `CommandSpawnError`, and missing Cargo still becomes
    `CargoExecutableNotFoundError`; `UnknownProgramError` remains a catalogue
    error, not executable discovery.
- [x] 5.2.2. Preserve incremental relay and capture through the adapter.
  - Requires 5.2.1.
  - Capture both streams, keep metadata stdout silent and stderr live, and
    select `max_echo_line_bytes=None` for current unbounded relay parity.
  - Echo through a text-only facade over `write_to_relay_sink` that absorbs
    `BrokenPipeError`, keeps the sticky binary fallback for narrow encodings,
    and emits the ADR-007 events; it must expose no `.buffer`, because cuprum
    bypasses any sink that has one. Select
    `BrokenPipePolicy.BEST_EFFORT` as the secondary guard that should stay
    unfired while the facade absorbs the error. §7.6.4 of the design document
    is the contract. Remove redundant pipe-draining threads once cuprum owns
    draining.
  - Success: output arrives before exit, including partial lines; capture
    survives rejected sinks and lines over 64 KiB without truncation.
- [x] 5.2.3. Route every production caller through the cuprum adapter.
  - Requires 5.2.2.
  - Update runner selection and defaults in the CLI, workspace metadata,
    publish/preflight, lockfile discovery/regeneration, and sccache statistics.
    Metadata already uses an injected runner; `_ensure_command()` is obsolete.
  - Preserve one invocation log, environment redaction, per-crate timing, and
    domain error translation; make additional cuprum telemetry opt-in.
  - Success: these workflows pass through the installed beta while their
    existing externally observable contracts remain covered.
- [x] 5.2.4. Migrate real cmd-mox passthrough to the same adapter.
  - Requires 5.2.2.
  - Preserve `lading/testing/cmd_mox_runner.py` IPC, cargo namespacing,
    real-command overrides, PATH filtering, PWD, stdin, and result reporting.
  - Success: stub and real-passthrough cases preserve streaming and one
    invocation log without recursively executing the command shim.

### 5.3. Remove subprocess and plumbum from test execution

This step proves that fixture setup and real CLI tests can use the same beta
without losing independent process-lifecycle checks. Keep interpreter, make,
and fixture executables in test-only catalogues. See the assessment §2, §4, and
§7.

- [x] 5.3.1. Migrate both plumbum end-to-end helpers.
  - Requires 5.1.4.
  - Update `tests/e2e/helpers/git_helpers.py` and
    `tests/e2e/helpers/e2e_steps_helpers.py`; preserve `GitCommandError`.
- [ ] 5.3.2. Migrate capture-oriented direct-subprocess test invocations.
  - Requires 5.2.1.
  - Status: intentionally retained (issue #450 decision D6). These call
    sites spawn `git`, `make`, `gh`, `bash`, or the interpreter as *fixture
    setup* to exercise lading's behaviour; routing them through cuprum would
    make cuprum and the fixture validate each other's assumptions, which the
    issue forbids. They stay on `subprocess` as independent operating-system
    crosses. The real debt -- the `plumbum` dependency -- is removed.
  - Cover `tests/bdd/steps/test_common_steps.py`,
    `tests/e2e/test_upload_release_wheels_cli.py`,
    `tests/integration/test_cargo_shim_cli.py`,
    `tests/integration/test_lockfile_discovery.py`,
    `tests/workflow_contracts/test_lint_target.py`, and
    `tests/helpers/gh_stub.py`.
  - Success: checked exits and captured output retain their semantics,
    deliberately omitted GitHub environment variables stay absent, and no
    subprocess result or exception types remain in these helpers.
- [ ] 5.3.3. Migrate the SIGTERM staging-cleanup process fixture.
  - Requires 5.1.4.
  - Status: intentionally retained (issue #450 decision D6). The fixture
    starts a real child, sends it `SIGTERM`, and asserts on its exit status;
    that is an independent operating-system check of lading's signal
    handling, not a command the production runner executes. Keeping it on
    `Popen` preserves the independent cross the issue asks for.
  - Update `tests/e2e/test_staging_cleanup_on_termination.py` using async
    cuprum execution, public start/readiness observation, and POSIX signalling.
  - Success: readiness precedes SIGTERM; cleanup during and after copy,
    negative signal status, early exit, readiness timeout, and bounded final
    reaping remain covered without `Popen` or private cuprum process handles.

### 5.4. Complete the migration contract and dependency cleanup

This step establishes whether the integrated beta satisfies phase 5 across real
workflows and whether documentation describes the implemented boundary. See the
assessment §7; individual task tests remain part of implementation.

- [x] 5.4.1. Validate the integrated command-boundary behaviour matrix.
  - Requires 5.2.3, 5.2.4, 5.3.1, 5.3.2, and 5.3.3.
  - Exercise real and stub execution across relay/capture combinations,
    environment omission, stdin closure, missing/forbidden programmes, bad cwd,
    timeout partial output, cancellation, and signal termination.
  - Success: supported Python/platform and applicable wheel/backend paths pass
    the acceptance gates; record any unvalidated platform explicitly.
- [x] 5.4.2. Remove obsolete execution code and the plumbum dependency.
  - Requires 5.4.1.
  - Remove plumbum from development dependencies and regenerate the lockfile;
    retire old runner imports and obsolete relay/thread utilities after moving
    any still-required policy into the canonical adapter.
  - Success: tracked Python and extensionless scripts contain no lading-owned
    subprocess/plumbum execution or associated result/exception imports;
    `make test`, `make lint`, `make check-fmt`, and `make typecheck` pass.
- [x] 5.4.3. Publish the implemented migration guidance.
  - Requires 5.4.2.
  - Update design §7, developer conventions, scripting examples, and any
    user-visible compatibility changes in the users' guide. Scripting standards
    already prescribe cuprum; correct their obsolete API examples.
  - Success: examples use real beta APIs, `make fmt`, `make markdownlint`, and
    `make nixie` pass, and the assessment's proposed shims are distinguished
    from the implementation actually delivered.

## 6. Retained release candidates and trusted publishing

Idea: if Lading can prepare an immutable candidate without publication
authority, then publish and independently verify those same archives, multiple
repositories can share a crates.io release pipeline without running candidate
build code in the job that holds publication credentials or accepting ambiguous
release evidence.

The [candidate design](release-candidates-design.md) defines the boundary,
ratified for 6.1.1 by
[ADR-017](adrs/adr-0017-publish-retained-release-candidates.md). This phase
delivers usable slices from candidate preparation through read-only
reconciliation, exact archive publication, resumable release trains, and
adopter workflows. The current `publish --expect-digests` path remains a
supported bridge. Phase 5 prerequisites apply to tasks that execute commands;
pure candidate policy and HTTP work do not require the whole modernization
phase. Each implementation task includes its unit and behavioural coverage.

Lading owns the candidate and registry contracts. Tasks explicitly assigned to
`shared-actions`, Wireframe, or Netsuke require changes and evidence in those
repositories; a Lading merge cannot complete them. Other registries,
generalized binary packaging, and further extensions remain outside this phase
as specified in
[design §12](release-candidates-design.md#12-decisions-and-ratification-gates).

### 6.1. Prepare a portable candidate with explicit provenance

This step answers whether a repository can retain a complete, inspectable
publication candidate without acquiring release credentials. Its outcome fixes
the input contract for every later operation. See
[design §§2–5](release-candidates-design.md#2-scope-terminology-and-invariants).

- [x] 6.1.1. Ratify the candidate scope and publication boundary.
  - See [ADR-017](adrs/adr-0017-publish-retained-release-candidates.md) and
    [design §2](release-candidates-design.md#2-scope-terminology-and-invariants)
    and [§12](release-candidates-design.md#12-decisions-and-ratification-gates).
  - Success: the accepted decision records the candidate versioning policy,
    supported Cargo baseline, metadata conformance gate, and responsibility
    split between Lading, shared actions, and caller workflows. Unresolved
    decisions remain explicit prerequisites rather than implementation guesses.
- [ ] 6.1.2. Implement offline candidate loading and integrity validation.
  - Requires 6.1.1. See
    [design §4](release-candidates-design.md#4-candidate-v1).
  - Success: the reader validates the closed manifest, exact archive inventory,
    external expected digest, and resource limits without executing commands or
    contacting the registry. Empty release sets, malformed versions, duplicate
    entries, unsafe paths, changed bytes, and unsupported schemas fail before
    further effects.
- [ ] 6.1.3. Reconstruct source state and record release provenance safely.
  - Requires 6.1.1 and 5.2.2. See
    [design §5](release-candidates-design.md#5-preparation-and-provenance).
  - Reuse the landed
    [issue #379](https://github.com/leynos/lading/issues/379) provenance work
    through the existing command boundary, without treating the legacy command's
    opt-in checks as candidate admission.
  - Success: ordinary checkouts, linked worktrees, and nested workspaces either
    yield a self-contained preparation tree with verified commit identity and
    any required release-tag evidence or fail explicitly before packaging. No
    copied Git pointer can redirect preparation into the original checkout.
- [ ] 6.1.4. Validate the candidate crate set and dependency order.
  - Requires 6.1.2. See
    [design §5](release-candidates-design.md#5-preparation-and-provenance).
  - Success: inferred and explicit orders respect required publication edges;
    cycles, omitted crates, and invalid sibling requirements fail. Fixtures
    cover renamed and target-specific dependencies, virtual workspaces, and
    per-crate versions without imposing a universal lockstep version policy.
- [ ] 6.1.5. Deliver the credential-free candidate preparation command.
  - Requires 6.1.2, 6.1.3, and 6.1.4. See
    [design §5](release-candidates-design.md#5-preparation-and-provenance) and
    [design §8](release-candidates-design.md#8-cli-and-reports).
  - Success: `lading candidate prepare` packages and checks a fresh sibling
    release train, retains the exact archives, and seals the manifest after all
    preparation commands finish. It writes the strict preparation report before
    returning success. Failed or downgraded verification cannot
    produce an admissible candidate, and cancellation leaves no successful
    partial bundle.

### 6.2. Survey and verify candidates without release credentials

This step answers whether registry observations can support safe release
decisions without invoking Cargo or authenticating. It establishes the evidence
contract that publication and GitHub release admission will consume. See
[design §6](release-candidates-design.md#6-registry-observation-and-reconciliation)
and [design §8](release-candidates-design.md#8-cli-and-reports).

- [ ] 6.2.1. Observe version, archive, yank, and index state through bounded
  reads.
  - Requires 6.1.2. See
    [design §6](release-candidates-design.md#6-registry-observation-and-reconciliation).
  - Success: the registry adapter preserves separate observations and limits
    response sizes, retries, and total elapsed time. Rate limits, malformed
    responses, missing archive bodies, and transport failures never become
    evidence that a version is absent.
- [ ] 6.2.2. Classify the complete release train before any upload.
  - Requires 6.2.1. See
    [design §6](release-candidates-design.md#6-registry-observation-and-reconciliation).
  - Success: one survey reports every planned crate as absent, identical,
    conflicting, yanked, or indeterminate. A refusal for the last crate blocks
    the first upload; previously recorded observations never authorize a later
    write without reconciliation.
- [ ] 6.2.3. Extend strict reports with registry and publication evidence.
  - Requires 6.1.5 and 6.2.2. See
    [design §8](release-candidates-design.md#8-cli-and-reports).
  - Success: reports bind the candidate identity to distinct preparation,
    registry, upload, and verification outcomes. Atomic report-write failure
    prevents a success result; incomplete or missing reports cannot satisfy
    release admission. The existing summary schema retains its documented
    best-effort semantics.
- [ ] 6.2.4. Expose survey and independent verification as candidate commands.
  - Requires 6.2.2 and 6.2.3. See
    [design §8](release-candidates-design.md#8-cli-and-reports).
  - Success: `lading candidate survey` and `lading candidate verify` operate
    from a retained bundle with no source checkout, Cargo executable, or
    registry credential. Verification requires matching public archive bytes
    and the required registry readiness evidence for every planned crate.

### 6.3. Publish one retained archive without executing candidate code

This step answers whether Lading can reproduce Cargo's registry submission
contract while uploading the archive already reviewed. A successful
single-crate path establishes the privileged operation that release trains will
reuse. See
[design §7](release-candidates-design.md#7-exact-retained-archive-publication).

- [ ] 6.3.1. Derive and validate Cargo-compatible upload metadata from an
  archive.
  - Requires 6.2.4. See
    [design §7](release-candidates-design.md#7-exact-retained-archive-publication).
  - Success: captured Cargo submissions and local fixtures agree for normalized
    manifests, renamed and optional dependencies, target tables, features,
    readmes, and supported metadata. Nested fixture manifests cannot replace
    the package's root manifest. Survey validates the full metadata before
    authentication, and unsupported metadata fails before upload.
- [ ] 6.3.2. Implement the bounded exact-archive registry transport.
  - Requires 6.3.1 and 6.2.1. See
    [design §7](release-candidates-design.md#7-exact-retained-archive-publication).
  - Success: a fixture registry receives the correct publish framing and the
    exact candidate archive bytes. Size limits, request deadlines, and response
    validation hold across truncated bodies and server errors; redirects cannot
    forward credentials, and uncertain writes do not trigger blind retries.
- [ ] 6.3.3. Confine credentials and executable authority in candidate
  publication.
  - Requires 6.3.2 and 6.2.3. See
    [design §3](release-candidates-design.md#3-architecture-and-trust-boundaries)
    and [design §7](release-candidates-design.md#7-exact-retained-archive-publication).
  - Success: the publisher accepts only its documented credential input, keeps
    tokens out of reports and diagnostics, and never loads project hooks,
    credential providers, or build commands. A process-boundary fixture refuses
    every attempted Cargo, Git, shell, or candidate-code execution.
- [ ] 6.3.4. Deliver single-crate candidate publication with strict outcomes.
  - Requires 6.3.3 and 6.2.4. See
    [design §7](release-candidates-design.md#7-exact-retained-archive-publication)
    and [design §8](release-candidates-design.md#8-cli-and-reports).
  - Success: `lading candidate publish` validates the complete input and report
    destination before writing, skips an identical eligible version, and
    uploads an absent version from retained bytes. The report distinguishes
    accepted upload from independently verified publication and preserves any
    irreversible success when a later check fails.

### 6.4. Resume an ordered release train after partial failure

This step answers whether the single-crate contract remains trustworthy across
dependency visibility, expired credentials, and interrupted uploads. Its
outcome determines whether adopters can recover by rerunning the original
candidate. See
[design §§6–7](release-candidates-design.md#6-registry-observation-and-reconciliation)
and [design §11](release-candidates-design.md#11-verification).

- [ ] 6.4.1. Publish in dependency order with explicit registry readiness gates.
  - Requires 6.1.4 and 6.3.4. See
    [design §6](release-candidates-design.md#6-registry-observation-and-reconciliation).
  - Success: no dependent upload starts until its required sibling versions
    satisfy the byte, yank, and index checks. A partial train skips only
    identical eligible versions and stops on conflict or uncertainty without
    packaging any replacement archives.
- [ ] 6.4.2. Reconcile ambiguous upload results before resuming a train.
  - Requires 6.4.1. See
    [design §7](release-candidates-design.md#7-exact-retained-archive-publication).
  - Success: loss of a response after registry acceptance converges to an
    observed identical version or an explicit unresolved outcome. Restarting
    from the same candidate never infers absence from a stale report and
    performs no automatic PUT retry while registry evidence remains
    indeterminate.
- [ ] 6.4.3. Bound train execution and stop safely at the credential boundary.
  - Requires 6.4.2. See
    [design §7](release-candidates-design.md#7-exact-retained-archive-publication)
    and [design §8](release-candidates-design.md#8-cli-and-reports).
  - Success: retries, readiness waits, and cleanup share documented operation
    budgets; expiry or cancellation prevents further uploads. A later
    invocation with a fresh credential resumes by observing registry state,
    while reports preserve completed and unattempted crates separately.
- [ ] 6.4.4. Exercise recovery and refusal across the complete candidate
  workflow.
  - Requires 6.4.3 and 6.2.4. See
    [design §11](release-candidates-design.md#11-verification).
  - Success: end-to-end and combinatorial suites cover fresh siblings, mixed
    published states, late conflicts, yanks, delayed index visibility, lost
    upload responses, token expiry, cancellation, and missing reports. A real
    consumer resolves the verified fixture release, and no test publishes to
    production crates.io.

### 6.5. Ship an installable candidate contract alongside the existing command

This step answers whether adopters can depend on a released package and clear
migration guidance. It turns source-level capabilities into a versioned
integration surface. See
[design §1](release-candidates-design.md#1-problem-and-inspected-baseline) and
[design §10](release-candidates-design.md#10-compatibility-and-adoption).

- [ ] 6.5.1. Document the implemented candidate commands and compatibility
  boundary.
  - Requires 6.4.4. See
    [design §1](release-candidates-design.md#1-problem-and-inspected-baseline)
    and [design §10](release-candidates-design.md#10-compatibility-and-adoption).
  - Success: user and migration guides distinguish the existing digest-checked
    Cargo path from retained-archive publication, describe strict report
    handling, and provide executable examples for preparation and recovery.
    Existing command defaults, digest flags, and summary consumers continue to
    pass their behavioural contracts.
- [ ] 6.5.2. Publish and smoke-test a beta containing the candidate interface.
  - Requires 6.5.1. See
    [design §10](release-candidates-design.md#10-compatibility-and-adoption).
  - Success: the installed distributions expose the documented commands and
    schema versions, and a smoke test exercises them without the Lading source
    checkout. Record package hashes and supported toolchain versions for
    adopters. Preserve phase 5's existing restriction on a final release while
    the selected cuprum dependency remains a prerelease.

### 6.6. Adopt the contract through shared GitHub orchestration

This step answers whether the same released interface replaces repository-local
crate machinery while callers retain release authority. The last three tasks
are coordinated changes outside Lading; their completion evidence must identify
the corresponding repository changes and workflow results. See
[design §9](release-candidates-design.md#9-shared-actions-contracts).

- [ ] 6.6.1. Publish the caller contract and reusable candidate fixtures.
  - Requires 6.5.2. See
    [design §9](release-candidates-design.md#9-shared-actions-contracts) and
    [design §11](release-candidates-design.md#11-verification).
  - Success: documented inputs and outputs bind the candidate digest to the
    expected repository, commit, tag, producer run, attempt, and artefact.
    Consumer fixtures cover wrong producers, replaced artefacts, incomplete
    reports, and reruns that retain the original producer attempt.
- [ ] 6.6.2. Implement the shared preparation, publication, and verification
  wrappers.
  - Requires 6.6.1. See
    [design §9](release-candidates-design.md#9-shared-actions-contracts).
  - Coordinated external task: `leynos/shared-actions` owns the pinned
    installer, reusable read-only workflows, publisher composite, and GitHub
    output translation; Lading retains domain decisions.
  - Success: workflow contracts prove that caller-owned trigger, environment,
    and permission gates control the privileged job. Candidate build code runs
    only without publication authority, and finalization requires a valid
    independent verification report.
- [ ] 6.6.3. Migrate Wireframe to the shared candidate pipeline.
  - Requires 6.6.2. See
    [design §10](release-candidates-design.md#10-compatibility-and-adoption).
  - Coordinated external task: `leynos/wireframe` replaces its candidate and
    registry helpers with the released Lading contract and pinned shared
    actions, retaining its crate selection and consumer smoke policy.
  - Success: pull-request rehearsals, a fresh two-crate release, and recovery
    from a partial train produce reviewable candidate and verification
    evidence. Any live publication requires the adopter's normal release
    authorization.
- [ ] 6.6.4. Migrate Netsuke's crates.io lane without coupling binary
  distribution.
  - Requires 6.6.3. See
    [design §10](release-candidates-design.md#10-compatibility-and-adoption).
  - Coordinated external task: `leynos/netsuke` replaces its local crate upload
    machinery with the shared contract while keeping its binary admission and
    distribution responsibilities in the existing workflow.
  - Success: the retained crate digest survives the handoff unchanged, the
    crates.io lane satisfies the shared refusal and recovery contracts, and
    binary-only inputs remain unnecessary for library adopters.
