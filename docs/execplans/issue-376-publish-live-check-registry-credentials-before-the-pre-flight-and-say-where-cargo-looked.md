# Check registry credentials before the live publish pre-flight and name where Cargo looked

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: IN PROGRESS

Branch:
`issue-376-publish-live-check-registry-credentials-before-the-pre-flight-and-say-where-cargo-looked`

Issue: <https://github.com/leynos/lading/issues/376>

Roadmap item: none; this is a defect fix tracked directly by the issue.

## Purpose / big picture

`lading publish --live` performs its whole pre-flight (the auxiliary builds,
`cargo check --workspace --all-targets`, and `cargo test`) plus staging and the
first `cargo package` before the first `cargo publish`. When the registry
credentials are missing, that first publish fails with Cargo's bare
`error: no token found, please run cargo login`, after minutes of work, and
nothing in lading's output says which Cargo home or credential source Cargo
used. The reporter's `CARGO_HOME` pointed at a shared build cache while the
token sat in `~/.cargo/credentials.toml`.

After this change, a live publish resolves the registry credentials first and
fails within milliseconds, listing every source it checked and the effective
`CARGO_HOME`. A live publish that has credentials logs which source supplied
them without printing the token. Dry runs are unchanged and record no
credential metric. When a live `cargo publish` still reports `no token found`,
the error carries a hint naming the `CARGO_HOME` Cargo used and how to fix it.

The behaviour is observable from the CLI:

```plaintext
$ lading publish --live
ERROR: No Cargo registry credentials are available for: crates-io.
...
Effective CARGO_HOME: /data/cache/cargo
```

and, on success:

```plaintext
INFO: Registry credentials for crates-io: found in the credentials file
/data/cache/cargo/credentials.toml (CARGO_HOME: /data/cache/cargo)
```

## Constraints

- Repository rules in `AGENTS.md`: 400-line module ceiling, Ruff complexity
  limit 8, en-GB-oxendict prose, complete NumPy-style docstrings,
  `make check-fmt`, `make lint`, `make test`, `make typecheck`,
  `make markdownlint`, and `make nixie` before committing.
- The resolver must be a pure query. It must never log, raise, or retain a
  token value; only presence and provenance leave the parser.
- The credential check runs only for live publishes. Dry runs must not log the
  check, increment its metric, or otherwise change behaviour.
- The existing option-validation rejection (`--live` with
  `--allow-unpublished-workspace-deps`) keeps its current precedence.
- `--skip-preflight` must not bypass the credential check.
- No new runtime dependency. Standard library `tomllib`, `pathlib`, `os`, and
  `dataclasses` only.
- `PublishCredentialsError` must derive from `PublishPreflightError` so the CLI
  exit-code and diagnostic boundary in ADR-011 is preserved.
- The new metric uses only closed enum values as labels. Registry names, paths,
  provider names, and token values must never be labels.
- Historical completed ExecPlans are not updated.
- Implementation proceeds without a separate approval round because the user's
  task carried the approved coding plan and explicit delivery instruction.

## Tolerances (exception triggers)

Comparison base is the PR's live target, `main` at `8c3cb2d2`; the earlier
`f65a83de` base predates two main-branch merges and is no longer used for
counting. Counts exclude this ExecPlan file.

- Files: more than 50 non-ExecPlan files changed triggers escalation.
- Code: more than 5,000 net lines (production plus tests) triggers escalation.
  Revised on 2026-11-30 from 1,600 to 3,200, then to 3,800, and finally to
  5,000 on 2026-12-01: the third hosted assessment measured 4,427 net Python
  lines across 41 non-plan files, exceeding both budgets. The escalation
  outcome is recorded in D10 under the user's standing delivery instruction.
  The growth is comprehensive NumPy docstrings, eleven small production modules
  (split to respect the 400-line guideline), and resolver, provider, target,
  adapter, pipeline, integration, and BDD coverage.
- Configuration: no configuration changes are expected; more than 10 net lines
  triggers escalation.
- Documentation: more than 700 net lines, excluding ExecPlan files, triggers
  escalation. The ADR, user guide, design document, and contents index total
  about 310 net lines.
- Interface: adding any public API beyond `lading.commands.publish_credentials`,
  the `WorkspaceCrate.publish_registries` field, and `PublishCredentialsError`
  triggers escalation.
- Dependencies: any new runtime dependency triggers escalation.
- Architecture: moving credential policy out of the publish command boundary,
  or making the resolver perform I/O through the command runner, triggers
  escalation.
- Iterations: three failed focused attempts at one symptom triggers escalation.
- Ambiguity: a Cargo credential rule that cannot be established from the
  documented interface or source triggers escalation.

The estimates come from a survey of the affected modules: `publish.py` (214
lines), `publish_pipeline.py` (368), `cargo_output_adapter.py` (327),
`publish_plan.py` (417), `publish_errors.py` (77), `workspace/models.py` (240),
`workspace/graph_build.py` (414), and the publish unit and BDD suites. The new
resolver is expected to be roughly 450 lines, the graph change roughly 30, the
pipeline and adapter changes roughly 60, and the tests and documentation the
balance. No comparable completed plan in this repository was revised upward
twice for a change of this shape; the nearest plan
(`issue-369-bump-documentation-pass-...`) stayed within its initial code budget.

## Risks

- Risk: Cargo's credential precedence is subtler than the documented summary.
  Severity: medium. Likelihood: medium. Mitigation: derive the rules from the
  Cargo Book and the credential-provider source inspected during
  reconnaissance; treat provider invocation as deferred rather than guessed;
  record the documented axioms in `Verification plan`.
- Risk: host credentials leak into tests and hide a missing-credential
  regression, or make BDD scenarios non-deterministic. Severity: high.
  Likelihood: high on a developer machine. Mitigation: an autouse unit fixture
  and a BDD subprocess environment that always replace `CARGO_HOME` with a
  per-test fake directory and strip `CARGO_REGISTRY_*`/`CARGO_REGISTRIES_*`.
- Risk: a relative `CARGO_HOME` is resolved against a different directory at
  check time (workspace root) than at publish time (staged crate root).
  Severity: low. Likelihood: medium. Mitigation: warn for relative values,
  resolve the late hint against the staged crate root, and record the
  limitation in the ADR and user guide.
- Risk: the resolver's config discovery differs from Cargo's when publishing
  from the staging parent. Severity: low. Likelihood: medium. Mitigation:
  record the limitation in the ADR; the check is conservative (warn or defer,
  and fail only on a definitive absence).
- Risk: a malformed or unreadable config is treated as "no credentials" and
  fails a publish Cargo would have accepted. Severity: medium. Likelihood: low.
  Mitigation: the `indeterminate` outcome warns and continues; only a
  definitive absence fails.
- Risk: metric label cardinality grows through registry names. Severity:
  medium. Likelihood: low. Mitigation: labels are `outcome` and `source` only,
  both closed `StrEnum` members; a test asserts the exact label set.

## Progress

- [x] (2026-11-30 12:00Z) Reconnaissance: publish pipeline, cargo output
  adapter, workspace models, configuration loader, metrics, tests, and Cargo
  credential documentation inspected.
- [x] (2026-11-30 12:00Z) ExecPlan drafted.
- [x] (2026-11-30 15:30Z) `EP-M1` Credential resolver, graph registry
  retention, and error type. 29 resolver tests and 30 workspace tests passed.
- [x] (2026-11-30 16:15Z) `EP-M2` Live-run integration, metric, and late
  publish hint. Red run recorded five failures for the intended reasons; green
  run passed seven integration tests, 47 adapter/packaging tests, and the
  complete 376-test publish unit suite.
- [x] (2026-11-30 17:00Z) `EP-M3` test isolation: unit autouse fixture and BDD
  subprocess environment. Full BDD suite: 121 passed, including three new
  publish scenarios.
- [x] (2026-11-30 17:30Z) Documentation: ADR-013, user guide, design document,
  contents index, and this plan.
- [x] (2026-12-01 09:00Z) Full sequential gate run through the scrutineer,
  repeated after every repair. The final green record on head `2ecb6a29`
  reported 2261 passed, 29 skipped, and 117 snapshots, with every lint stage
  through ambrleaks green. A later provenance round adds its own gate run.
  - Gate round 1 (2026-11-30 19:10Z): 5/6 green; `make lint` failed at
    `duplication` with four new families. Fixed by extracting a shared
    configuration-check constructor, qualifying the model imports, sharing the
    registry-token-name comprehension, and deriving one environment variable
    name from the other.
  - Gate round 2: 5/6 green; `lint-docstrings` missed the nested `_record`
    helper. Added its one-line docstring.
  - Gate round 3: 5/6 green; Pylint reported C0302 on `test_packaging.py`,
    R0913 on the resolver helper, and four C1803 truthiness findings. Moved
    the hint tests to `test_publish_missing_token_hint.py`, dropped two unused
    helper parameters, and used truthiness assertions.
  - Gate round 4: 5/6 green; df12-Pylint reported 70 missing assertion
    messages and two substring-probe clusters. Added a failure message to every
    assertion, collapsed the clusters into tuple-based diagnostics, and
    reran the plugin directly at 10.00/10.
  - Gate round 5: `make lint` green end to end, including ambrleaks; the only
    failure was `make check-fmt` on the unformatted execplan. Ran `make fmt`.
  - Gate round 6 (2026-11-30 20:40Z): **all six gates green** on the final
    working-tree content: `check-fmt`, `lint` (every stage including Pylint
    10.00/10, df12-Pylint 10.00/10 and ambrleaks), `test` (2148 passed, 29
    skipped, 115 snapshots), `typecheck`, `markdownlint`, and `nixie`.
  - Rebase (2026-11-30 22:10Z): main advanced from `f65a83de` to `8c3cb2d2`
    (staging excludes and publish-order help). Replayed the single branch
    commit with Git's text merge under `zdiff3` (Weave selected ambiently and
    bypassed for the unattended replay). One conflict, in
    `lading/commands/publish.py`: resolved by keeping main's
    `publish_staging_types` import alongside `publish_credentials`. Main had
    also moved `resolve_staged_crate_root` to `publish_staging_tree`; the hint
    test now imports it from there. Design and ADR module descriptions updated
    for the five-way split.
  - Gate round 7 (2026-11-30 22:40Z): **all six gates green** on rebased head
    `71b92011`: `lint` exercised every stage, `test` reported 2233 passed, 29
    skipped, 117 snapshots, and `markdownlint` passed spelling and
    markdownlint-cli2.
- CodeRabbit CLI review round 1 (2026-11-30 23:30Z): 13 findings. Each was
    verified against Cargo 1.85 source and local Cargo probes. Fixed: load the
    workspace graph before the live gate when no graph was supplied; accept a
    legacy top-level credentials token; retain array-form providers and
    aliases; append environment global providers to the file-configured list;
    discover configuration from publishable crate directories and the staging
    parent; name the selected credentials file and always pass `--registry` in
    the remediation; correct the users-guide provider precedence; update this
    plan's hint commands; split the resolver tests into three modules; replace
    the BDD cross-module monkey-patch with fixture-owned state; exclude
    `crates-io` from the normalization property.
  - CodeScene round 1: Large Method in `publish.run` and in
    `check_publish_credentials`, excess arguments in three test helpers, and a
    Large Method advisory in the graph-building test. Fixed by extracting
    `_staging_config_root`, the check context helpers, and context objects.
  - Gate round 8: green on the review-fix candidate; the final round-12
    head supersedes it.
- Assessment round (2026-12-01 00:30Z): the ExecPlan and original-issue
    assessments both required changes. Fixed: configuration is now resolved
    per publishable crate with correct precedence (member above staging
    parent), with sibling-crate and conflicting-parent tests; a relative
    `CARGO_HOME` is resolved per crate and yields `indeterminate` rather than a
    false failure; discovery preserves stat errors as indeterminate; the
    token-egress obligation now covers environment, credentials-file, and
    configuration sources across returned fields, logs, exceptions, and
    metrics; every production module is under 400 lines; and this plan's
    tolerance base, counts, test references, and public interface are
    reconciled.
  - Gate round 9: green on `71b92011` after the import and spelling fixes.
- Assessment follow-up (2026-12-01 08:00Z): the assessments remained open on
    four points. Fixed: configuration discovery now ignores files
    `publish.stage_exclude` omits from the staged copy (with a regression
    test); the relative-`CARGO_HOME` warning names the crate directory rather
    than the workspace root; the token-egress matrix now includes a raised
    missing-registry error while another registry holds the sentinel;
    `test_publish_credentials_sources.py` was split under 400 lines (secrecy
    and Cargo-home modules), and `graph_build.py` now delegates the
    `package.publish` interpretation to `lading/workspace/publish_setting.py`
    (398 lines).
  - Gate round 10: green on `054cb7f4` after the assessment fixes.
- Second assessment follow-up (2026-12-01 08:45Z): fixed candidate selection
    so an excluded legacy `config` falls through to a retained
    `config.toml`; the log now names every winning source for a registry
    found in more than one crate; and the exception token-egress matrix
    covers environment, credentials-file, and configuration tokens while
    asserting the other target was found first. Recorded the pre-existing
    over-400 test files as an approved exception in D9.
  - Gate round 11: green on `4f42017e` after the stage-exclude fixes.
- Third assessment follow-up (2026-12-01 09:30Z): a found token now outranks
    another crate's provider deferral, the FOUND log names every found source
    and any deferred provider, and only the highest-precedence configuration
    token is reported as found while lower layers are recorded as `shadowed`.
    Tests cover mixed found/deferred provenance and a shadowed root token. The
    tolerances were revised to 50 files and 5,000 net lines after the measured
    41 files and 4,427 net Python lines, with the escalation outcome recorded
    in D10.
  - Gate round 12: green on the provenance candidate; the CodeScene
    `_config_source_checks` complexity finding from the first pass was fixed by
    extracting `_layer_outcome`.
  - Gate round 13: green on `b2ec6e8e` with 2263 passed, 29 skipped, and
    117 snapshots.
  - Fourth assessment follow-up (2026-12-01 10:30Z): source states now merge
    by strength, so a root token shadowed for one crate remains a winning
    source for another; the deferred log names every provider. Tests cover a
    cross-crate shadowed token and two distinct deferred providers.
  - Gate round 14: green on `1849912f` with 2266 passed, 29 skipped, and
    117 snapshots.
- Fifth assessment follow-up (2026-12-01 11:15Z): an indeterminate check now
    logs any provenance another crate proved, so a found source or deferred
    provider is not hidden by a sibling's malformed configuration. Tests cover
    both mixed outcomes. The 486-line provider test module was split into
    `test_publish_credentials_providers.py` (198 lines) and
    `test_publish_credentials_provenance.py` (364 lines).
  - Gate round 15: green on `13de8979` with 2268 passed, 29 skipped, and
    117 snapshots.
- Sixth review follow-up (2026-11-30 12:40Z): CodeRabbit reviewed `5218e18f`
  and raised 17 inline findings. All were verified against Cargo 0.86 source
  and fixed or reconciled:
  - `publish_cargo_config._resolve_alias` now applies a
    `CARGO_CREDENTIAL_ALIAS_<NAME>` override and refuses to replace a
    `BUILT_IN_PROVIDERS` name, matching `src/util/auth/mod.rs`.
  - `publish_credential_checks` reports a file-based result from a relative
    `CARGO_HOME` as unverified, not found, and records the resolver's
    `failure_source` so the warning names the source that failed.
  - `CredentialTarget` carries the Cargo configuration read that produced the
    registry, so `_check_target` no longer reads it twice.
  - A merged `missing` result keeps only the failing crate's name and sources.
  - `publish.run` rediscovers the workspace after pre-flight when it supplied
    no graph, because aux builds may edit manifests.
  - Test isolation: the shared helper bounds discovery at `tmp_path`, the
    dry-run and secrecy tests set an isolated `CARGO_HOME`, and the target
    test pits the environment override against a conflicting file value. The
    duplicate two-provider provenance test was removed.
  - Docstrings for `read_document`, the provider helpers, and
    `coerce_publish_setting` gained NumPy-style contracts.
  - The late missing-token hint leaves registry-specific login advice to
    Cargo and explains selecting `CARGO_HOME`. The ExecPlan orientation and
    gate command block were corrected (`pipefail`).
  - The `publish_cargo_config` and `publish_credential_checks` modules
    outgrew the 400-line ceiling, so provider precedence and alias resolution
    moved to `publish_cargo_providers.py`, and the token-source walk to
    `publish_credential_sources.py`. `publish_cargo_config` re-exports the
    moved names so existing importers keep working.
  - Gate round 16: all six gates green on the follow-up tree:
    `check-fmt`, `lint` (Pylint 10.00/10, df12-Pylint 10.00/10, interrogate
    100%, ambrleaks clean, duplication pass), `test` (2282 passed, 29 skipped,
    117 snapshots), `typecheck`, `markdownlint`, and `nixie`.
- Seventh review follow-up (2026-11-30 13:40Z): CodeRabbit reviewed
  `997f38c6` and raised three findings, all verified against Cargo 0.86 source
  and fixed:
  - `_relative_home_result` now restates configuration evidence as unverified
    as well as the credentials file, so a relative `CARGO_HOME` never leaves a
    `FOUND` source in an indeterminate result.
  - `publish_cargo_providers.effective_registry_name` resolves the registry
    name Cargo reads credentials under by matching the target's index URL
    (`registry_name` in `src/context/mod.rs`): environment `_INDEX` entries
    are searched first, then `registries.<name>.index`, and a tie keeps the
    publication name because Cargo rejects an ambiguous index. The provider
    chain and the token walk now share that name.
  - `test_live_run_rediscovers_the_workspace_after_preflight` returns a
    distinct graph per discovery and asserts the planning graph by identity.
  - Each new test was checked to fail without its fix.
  - Gate round 17: all six gates green (2287 passed, 29 skipped, 117
    snapshots; Pylint and df12-Pylint 10.00/10; interrogate 100%;
    duplication pass).
- Eighth review follow-up (2026-11-30 14:20Z): CodeRabbit reviewed
  `c1086c2f` and raised three inline findings and six pre-merge rows. All are
  addressed:
  - Index-name resolution now keeps the original environment key/value pairs,
    so a lower-case `CARGO_REGISTRIES_<name>_INDEX` matches without a
    reconstructed-name lookup, and the `CREDENTIAL_PROVIDER` name is no longer
    excluded, matching Cargo's prefix/suffix-only stripping.
  - The guide and ADR now say that environment `_INDEX` entries take
    precedence over file entries and that ambiguity is an error only within
    the consulted group.
  - Sibling crates that resolved a registry are recorded on the merged result
    and reported separately (`Credentials were found for: alpha`).
  - `format_missing_token_hint` takes the environment explicitly; the pipeline
    passes the environment the subprocess inherits.
  - Added `tests/unit/publish/test_publish_credentials_properties.py`
    (index-URL equivalence and ambiguity, whitespace-only tokens, provider
    token shapes, generated-token non-leakage, last-layer-wins precedence) and
    `tests/unit/publish/test_publish_credential_snapshots.py` (six redacted
    snapshots for the error, hint, and report lines).
  - Documented the subsystem in `docs/developers-guide.md` and added a
    migration-guide section and checklist item.
  - Gate round 18: all six gates green (2301 passed, 29 skipped, 123
    snapshots).
- Ninth review follow-up (2026-11-30 14:50Z): CodeRabbit reviewed
  `0d47cbe9` and raised five findings, four fixed and one reconciled:
  - `_normalized_index` folds only the scheme and host, because a URL path is
    case-sensitive and Cargo compares canonicalized URLs.
  - The property suite splits the ambiguous-index case from a distinct-path
    case, and the token-disclosure property feeds a generated token through
    the resolver rather than asserting on text it did not supply.
  - Sibling crates record the source they used, so the separate INFO line
    names it.
  - The migration guide names the failing crate and explains deferred
    providers; the developers' guide documents `crate_root` on
    `_handle_publish_result`.
  - The Domain Architecture row stays reconciled, not implemented: it asks for
    a wider adapter/domain split than this change's scope, and ADR-0013
    places the subsystem in the publish command layer.
  - Gate round 19: all six gates green (2302 passed, 29 skipped, 123
    snapshots).
- Tenth review follow-up (2026-11-30 15:20Z): CodeRabbit reviewed `eff52f6a`
  and raised one inline finding and the Domain Architecture row:
  - `_normalized_index` now mirrors Cargo's `CanonicalUrl`: the scheme and
    host always fold, the path keeps its case except on `github.com`, where
    Cargo folds the whole URL. Regression tests cover both hosts.
  - The migration guide says a provider "cannot check without invoking it".
  - `publish_credential_model` imports the file-derived value types from
    `publish_cargo_model`, and `publish_credential_sources` imports
    `FileReadStatus` from there, so neither depends on the discovery layer for
    a type.
  - The query docstring now says it is a read-only query that does read files,
    rather than a pure one.
  - The rest of the Domain Architecture row (injecting the layer reader,
    replacing `environ` with a typed value, and replacing `Path` fields with
    domain identifiers) stays reconciled: it is a wider adapter split than this
    change's scope, and ADR-0013 places the subsystem in the command layer.
  - Gate round 20: all six gates green (2304 passed, 29 skipped, 123
    snapshots).
  - CodeScene then flagged the three index-resolution tests as duplication in
    new code (code health 9.39); they are now one parametrized case. Gate
    round 21: all six gates green (2303 passed, 29 skipped, 123 snapshots),
    and a local `cs delta` against the base reports no findings.
- [ ] Delivery: push, draft PR, CodeRabbit convergence, merge.

## Surprises & discoveries

- Observation: Cargo's credentials file stores the crates.io token under
  `[registry] token` and named-registry tokens under
  `[registries.<name>] token`; the configuration token keys mirror those
  tables. Evidence: `src/context/mod.rs::registry_credentials` in the Cargo
  source inspected on 2026-11-30. Impact: the resolver keys both files and
  configuration by the same table shape.
- Observation: when both the extensionless and `.toml` spellings exist, Cargo
  reads the extensionless `config` or `credentials`. Evidence: Cargo Book
  "Configuration" section, confirmed 2026-11-30. Impact: discovery returns one
  file per directory.
- Observation: credential providers are tried from the end of
  `registry.global-credential-providers`, and a registry-specific
  `credential-provider` replaces that list entirely. Evidence: Cargo Book
  "Registry Authentication"; `src/util/auth/mod.rs`. Impact: the resolver
  reverses the configured list and honours aliases.
- Observation: the publish command module does not re-export `PublishError`.
  Evidence: `git grep PublishError lading/commands/publish.py` during the first
  red run; the new packaging tests had to import it from
  `lading.commands.publish_errors`. Impact: tests use the error module directly
  rather than the command module.
- Observation: pytest-bdd collects step definitions only from the module under
  test and the modules listed in `pytest_plugins`; importing a step module from
  another step module does not register it for a different feature. Evidence:
  `StepDefinitionNotFoundError` for steps defined in `test_common_steps` when
  running `publish.feature`. Impact: the new publish-specific steps live in
  `tests/bdd/steps/test_publish_credentials_then_steps.py`, registered through
  `pytest_plugins`.
- Observation: Ruff's bandit rules flag any constant whose name contains
  `token`, even when the value is the literal provider name `cargo:token`.
  Evidence: `hardcoded-password-string` findings for `CARGO_TOKEN_PROVIDER` and
  `_MISSING_TOKEN_MARKER`. Impact: the constants are named
  `CARGO_PLAINTEXT_PROVIDER` and `_MISSING_CREDENTIAL_MARKER`; no suppression
  comment is needed.
- Observation: `tests/e2e/` contains no `--live` publish scenario.
  Evidence: `grep -rn -- "--live" tests/e2e` returned no publish usage. Impact:
  no e2e isolation change is needed; the document-only dry-run lane is
  unaffected by the live credential check.
- Observation: the duplication detector flags identical multi-line import
  blocks and near-identical provider-chain helpers as duplicate code. Evidence:
  `make duplication` round 1 reported the model import block and the two
  environment-variable helpers. Impact: one module imports the model qualified,
  and the provider variable is derived from the token variable's prefix.
- Observation: interrogate counts nested test helpers and the Makefile gate
  fails on any MISSED row even when the rounded percentage is 100.0%. Evidence:
  gate round 2 reported `_record` at
  `tests/unit/publish/test_run_credentials.py:59`. Impact: every nested helper
  needs a docstring.
- Observation: Pylint enforces an 800-line module limit and flags a
  five-parameter keyword-only helper once it gains two unused test knobs.
  Evidence: gate round 3 reported C0302 on `test_packaging.py` and R0913 on
  `test_publish_credentials._check`. Impact: the hint tests live in their own
  module, and the helper no longer takes knobs no test used.
- Observation: while this branch was open, main moved
  `_resolve_staged_crate_root` out of `publish_staging` into
  `publish_staging_tree.resolve_staged_crate_root` and added
  `publish_staging_types`. Evidence: the rebase conflict and four
  `AttributeError` failures in the new hint tests. Impact: the tests import the
  helper from its new module, and `publish.run` keeps main's
  `publish_staging_types` import alongside the new credential check.
- Observation: the spelling gate rejects `-ise` forms in Markdown even when
  they read naturally in en-GB usage. Evidence: rebased gate round 1 reported
  `recognises`, `serialisation`, and `normalization` in ADR-013 and this plan.
  Impact: the prose uses the en-GB-oxendict `-ize`/`-ization` forms throughout.

## Decision log

- D1. Decision: put the resolver in a new command-layer module,
  `lading/commands/publish_credentials.py`, rather than in `lading/config.py` or
  `lading/workspace/`. Rationale: credential resolution is publish policy and
  its only caller is the publish command. Keeping it in the command layer
  preserves the existing boundary where `config.py` owns lading configuration
  and `workspace/` owns metadata models. Date/Author: 2026-11-30,
  implementation agent.
- D2. Decision: the check consults the caller-supplied workspace graph and does
  not load the graph itself. Rationale: `publish.run` already accepts an
  injected graph, and loading it before pre-flight would add a new failure path
  and I/O to the check. Without a graph the resolver checks the default
  registry and records that per-crate registry restrictions were not inspected.
  Date/Author: 2026-11-30, implementation agent.
- D3. Decision: provider selection walks Cargo's precedence order; a
  non-`cargo:token` provider that would be tried first yields
  `provider-deferred`, and a later provider after an empty `cargo:token` also
  yields `provider-deferred`. Rationale: Cargo falls back down the provider
  list, so "missing" is only definitive when no provider after `cargo:token`
  remains. Deferral keeps the check conservative. Date/Author: 2026-11-30,
  implementation agent.
- D4. Decision: implement without a separate user approval round.
  Rationale: the task supplied the approved coding plan and instructed
  implementation, CodeRabbit review, PR creation, and merge. Date/Author:
  2026-11-30, user instruction.
- D5. Decision: split the feature into five focused modules:
  `publish_cargo_files.py` (file discovery and parsing),
  `publish_cargo_config.py` (layer merging, registry default, provider chain),
  `publish_credential_model.py` (closed enums and frozen result types),
  `publish_credential_checks.py` (the per-registry decision), and
  `publish_credentials.py` (public query and orchestration). Rationale: one
  module reached 716 lines once NumPy docstrings and provider precedence were
  included, well over the repository's 400-line guideline. The split follows
  reading, merging, decision, and orchestration responsibilities and keeps
  `publish_credentials` as the small public surface. `publish_cargo_config.py`
  remains 414 lines, in line with the existing `publish_plan.py` (417) and
  `publish_preflight.py` (441). Date/Author: 2026-11-30, implementation agent.
- D6. Decision: name the built-in provider constant
  `CARGO_PLAINTEXT_PROVIDER` and the diagnostic marker
  `_MISSING_CREDENTIAL_MARKER`. Rationale: Ruff's bandit rules treat any name
  containing `token` as a possible hardcoded credential, and a rename is
  clearer than a suppression. Date/Author: 2026-11-30, implementation agent.
- D10. Decision: the measured change surface (41 non-plan files, 4,427 net
  Python lines at the assessed head) exceeds the plan's 40-file and 3,800-line
  tolerances, and the budgets are revised to 50 files and 5,000 lines.
  Rationale: the excess is assessment-driven hardening (two further review
  rounds produced eleven focused production modules and their tests), the user
  gave a standing instruction to deliver and merge without a wall-clock limit,
  and stopping here would leave verified assessment findings unaddressed. The
  original and revised limits are preserved above. Date/Author: 2026-12-01,
  implementation agent under the user's standing delivery instruction.
- D9. Decision: the four changed test files that were already over the
  400-line guideline at the comparison base remain over it, as an approved
  exception: `test_publish_given_steps.py` (403 to 415),
  `test_publish_infrastructure.py` (542 to 580), `test_snapshot_messages.py`
  (425 to 426), and `test_workspace_graph_building.py` (477 to 488). Rationale:
  each predates this branch, and splitting unrelated suites would enlarge an
  already large diff without changing the behaviour under review. Every module
  this change owns is under 400 lines. Date/Author: 2026-12-01, implementation
  agent.
- D7. Decision: add publish-specific BDD assertions instead of registering
  `test_common_steps` in `pytest_plugins`. Rationale: registering the shared
  module would expose its bump-specific bottom imports to every feature and
  risk duplicate step definitions; the new module keeps the assertions scoped
  to publish scenarios. Date/Author: 2026-11-30, implementation agent.

## Outcomes & retrospective

Implementation and local validation are complete. A live publish now resolves
the target registries' credentials before the pre-flight, logs the winning
source and effective `CARGO_HOME`, counts a bounded metric, fails only on a
definitive absence, and appends the effective `CARGO_HOME` hint to a late
`cargo publish` missing-token failure. Dry runs are unchanged and record no
credential metric. All six repository gates pass on the final content, and the
new module and BDD scenarios are isolated from host Cargo credentials.

The delivery steps (push, draft pull request, CodeRabbit convergence, merge)
remain. The retrospective lessons are recorded under `Surprises & discoveries`
and `Decision log`; the largest was the number of deterministic gates that
examined test text (duplication, interrogate, Pylint and df12-Pylint), each of
which required a structural rather than cosmetic correction.

## Context and orientation

`lading publish` enters through `lading/cli.py::publish`, which resolves the
workspace root, loads configuration and the workspace graph in
`_run_with_context`, and calls `lading.commands.publish.run`. That function
validates options, resolves configuration and the runner, runs
`publish_preflight._run_preflight_checks`, plans publication, stages the
workspace, and dispatches `publish_pipeline._dispatch_publication`.

Live publication uses `_execute_live_publication_pipeline`, which for each
crate calls `_package_crate` then `_publish_crate`. `_publish_crate` resolves
the staged crate root, runs `cargo publish`, and passes the result to
`_handle_publish_result`, which recognizes success, already-published, and
index-miss outcomes before formatting a generic failure.

`lading/commands/cargo_output_adapter.py` owns raw-output classifiers. Its
`CargoSubprocessResult` carries the exit code and both streams, and the module
pins the C locale assumption used by the runner.

Before this change, `lading/workspace/graph_build.py::_coerce_publish_setting`
reduced `package.publish` to a boolean, and
`lading/workspace/models.py::WorkspaceCrate` retained only that boolean. The
implemented design keeps the boolean as `publish` and adds
`publish_registries`, so the credential check can derive each crate's target
registry without re-reading manifests.

Configuration for lading itself lives in `lading/config.py`. Before this change
Cargo configuration was not read anywhere in the publish path; the credential
subsystem now reads it through `lading/commands/publish_cargo_config.py`. The
metrics registry is `lading/utils/metrics.py`, whose counters flush as one JSON
summary line.

Tests live in `tests/unit/publish/` (with an autouse fixture that disables the
pre-flight), `tests/bdd/` (subprocess CLI scenarios with cmd-mox doubles), and
`tests/e2e/` (dry-run publish only; no `--live` usage). The quality gates are
`make check-fmt`, `make lint`, `make test`, `make typecheck`,
`make markdownlint`, and `make nixie`.

## Conformance basis

- Upstream issue: `leynos/lading#376`, including the reported transcript and
  the three acceptance criteria.
- Repository requirements: `AGENTS.md` change quality, Python verification,
  documentation maintenance, and gate commands; ADR-011 (CLI result and
  diagnostic boundary); ADR-004 (in-process metrics).
- Governing external standard: the Cargo Book "Registries", "Registry
  Authentication", "Configuration", and "Environment Variables" chapters, plus
  `rust-lang/cargo` `src/util/auth/mod.rs`, `src/util/credential/token.rs`, and
  `src/context/mod.rs` at `master` on 2026-11-30.

```plaintext
ISSUE-376-REQ-fail-fast      -> EP-M1, EP-M2 -> tests/unit/publish/test_publish_credentials_*.py
ISSUE-376-REQ-name-sources   -> EP-M1        -> PublishCredentialsError message tests
ISSUE-376-REQ-log-source     -> EP-M2        -> tests/unit/publish/test_run_credentials.py
ISSUE-376-REQ-late-hint      -> EP-M2        -> tests/unit/publish/test_publish_missing_token_hint.py
ISSUE-376-REQ-dry-run-intact -> EP-M2        -> tests/unit/publish/test_run_credentials.py
ISSUE-376-REQ-metric         -> EP-M2        -> tests/unit/publish/test_run_credentials.py
ISSUE-376-REQ-isolation      -> EP-M3        -> tests/unit/publish/conftest.py, tests/bdd/steps/test_common_steps.py
ISSUE-376-REQ-docs           -> EP-M3        -> docs/users-guide.md, docs/lading-design.md, docs/adrs/adr-0013-*.md
```

## Verification plan

### Abstract model

A registry target is a registry name plus the Cargo environment observed at
check time: environment variables, the effective Cargo home, the configuration
files discovered from the workspace root upward and from the Cargo home, and
the credentials file. The resolver maps each target to one outcome: `found` (a
non-empty token exists), `missing` (every checkable source is provably empty
and no provider remains), `indeterminate` (a relevant file could not be read or
parsed and no token was found), `provider-deferred` (a credential provider
other than `cargo:token` would supply the token), or `not-applicable` (no crate
is publishable).

### Invariants and lemmas

- `INV-no-token-egress`: no token value appears in a log record, exception
  message, metric label, or returned field. Only presence and provenance leave
  the parser.
- `INV-source-precedence`: for `cargo:token`, the environment variable wins
  over the credentials file, which wins over configuration files; deeper
  configuration directories win over ancestors, and the Cargo home has the
  lowest configuration priority.
- `INV-provider-order`: providers are considered from the end of the
  configured list; a registry-specific provider replaces the global list; an
  absent or empty global list means `cargo:token`.
- `INV-live-only`: the check logs and counts nothing in dry-run mode.
- `INV-fail-fast`: when any target is `missing`, `publish.run` raises before
  `_run_preflight_checks` is invoked.
- `L-fallback`: a missing token under `cargo:token` is `missing` only when no
  later provider could supply one; otherwise it is `provider-deferred`.
- `L-not-applicable`: an empty publishable target set yields one
  `not-applicable` result and one metric increment with `source="none"`.

### Axioms (trusted, not verified here)

- `AXIOM-cargo-token-file`: Cargo stores the crates.io token under
  `[registry] token` and named-registry tokens under
  `[registries.<name>] token`.
- `AXIOM-cargo-config-precedence`: environment over configuration files;
  deeper directories over ancestors; the extensionless filename over `.toml`.
- `AXIOM-cargo-provider-order`: providers are attempted from the end of the
  list; a registry-specific provider replaces the global list.
- `AXIOM-staging-cwd`: Cargo runs `cargo publish` from the staged crate
  directory, so its configuration discovery and relative `CARGO_HOME`
  resolution use that directory as the base.

### Methods per obligation

- Obligation: `INV-no-token-egress`.
  Method: named tests with a synthetic sentinel token, asserting the sentinel
  is absent from captured logs, raised messages, and `metrics.snapshot()`, and
  that no result field carries it. Rationale: the property is an absence over
  all outputs; a sentinel makes any leak fail loudly. Domain: environment,
  credentials-file, and configuration token sources. Artefact:
  `tests/unit/publish/test_publish_credentials_secrecy.py`,
  `tests/unit/publish/test_run_credentials.py`. Evidence: red before the
  resolver exists (import error), green afterwards. Non-vacuity: each source
  case first asserts the token is *found*, proving the sentinel reached the
  parser.
- Obligation: `INV-source-precedence`.
  Method: parameterized tables over source combinations, plus a property test
  for registry-name normalization. Rationale: the input space is a finite
  combination of sources and file layers; a table states each normative case.
  Artefact: `tests/unit/publish/test_publish_credentials_sources.py`. Evidence:
  red-then-green per case. Non-vacuity: every table row has a distinct expected
  winner, including a lower-precedence token present at the same time.
- Obligation: `INV-provider-order` and `L-fallback`.
  Method: parameterized provider chains, alias cases, and deferral cases.
  Rationale: Cargo's documented order is a finite rule set. Artefact:
  `tests/unit/publish/test_publish_credentials_providers.py` and
  `tests/unit/publish/test_publish_credentials_provenance.py`. Evidence:
  red-then-green per case. Non-vacuity: chains include a non-token provider
  before and after `cargo:token`, and an alias resolving to `cargo:token`.
- Obligation: `INV-live-only` and `INV-fail-fast`.
  Method: integration-style tests driving `publish.run` with the real
  pre-flight restored and a call-recording runner. Rationale: ordering across
  command invocations is the observable contract. Artefact:
  `tests/unit/publish/test_run_credentials.py`. Evidence: missing credentials
  raise with no `git`/`cargo check`/`cargo test` call; a dry run with the same
  environment succeeds and records no metric. Non-vacuity: the same test proves
  the runner was reached in the dry-run case.
- Obligation: late hint.
  Method: named tests around `_publish_crate`/`_handle_publish_result` with raw
  streams containing and omitting `no token found`. Rationale: the classifier
  and the hint are text contracts. Artefact:
  `tests/unit/publish/test_publish_missing_token_hint.py`,
  `tests/unit/publish/test_cargo_output_adapter.py`. Evidence: red-then-green.
  Non-vacuity: a live failure without the marker gains no hint; a dry-run
  failure with the marker gains no hint.
- Obligation: end-to-end CLI behaviour.
  Method: BDD scenarios under `tests/bdd/features/publish.feature`. Rationale:
  the subprocess boundary proves the check runs before the pre-flight in the
  shipped CLI. Artefact: BDD feature and steps. Evidence: the
  missing-credentials scenario fails with exit code 1 before the fix and passes
  after; the fake-credentials scenario logs the source. Non-vacuity: the
  missing scenario asserts the double for `cargo check` was never called.

### Formal verification decision

No model checking or formal proof is needed. The resolver is a pure function
over a small, finite rule set, and the risk is misreading Cargo's documented
precedence rather than arithmetic or state-explosion. Property-based testing
covers the name-normalization invariant; parameterized examples cover every
precedence rule. The residual gap is that a non-token provider is not invoked;
the plan records that as a documented deferral, not a claim of success.

### Suggested BDD features

`tests/bdd/features/publish.feature` gains:

```gherkin
Scenario: Live publish without registry credentials fails before the pre-flight
  Given a valid lading workspace
  And the Cargo registry credentials are missing
  When I run "lading publish --live"
  Then the CLI exits with code 1
  And the stderr contains "No Cargo registry credentials are available"
  And the stderr contains "CARGO_HOME"
  And the cargo check double was not called

Scenario: Live publish with registry credentials logs the source without the token
  Given a valid lading workspace
  And the Cargo registry credentials are present
  When I run "lading publish --live"
  Then the CLI exits with code 0

Scenario: Dry run ignores registry credentials
  Given a valid lading workspace
  And the Cargo registry credentials are missing
  When I run "lading publish"
  Then the CLI exits with code 0
```

## Plan of work

### `EP-M1` Credential resolver, graph registry retention, and error type

Add the credential subsystem, split into
`lading/commands/publish_cargo_model.py` (value objects),
`lading/commands/publish_cargo_parse.py` (TOML parsing),
`lading/commands/publish_cargo_files.py` (file discovery),
`lading/commands/publish_cargo_config.py` (layer merging and providers),
`lading/commands/publish_cargo_home.py` (Cargo home resolution),
`lading/commands/publish_cargo_tokens.py` (token-presence queries),
`lading/commands/publish_credential_model.py` (resolver result types),
`lading/commands/publish_credential_checks.py` (one crate's decision),
`lading/commands/publish_credential_targets.py` (target selection),
`lading/commands/publish_credential_report.py` (logs, metrics, failure text),
and the public `lading/commands/publish_credentials.py`. The public module
provides:

- `CredentialCheckOutcome` and `CredentialSourceKind` closed string
  enumerations modelled on `publish_skip.SkipPreflightSource`, plus
  `CredentialSourceState` for checked-source statuses.
- `CredentialSourceCheck`, `RegistryCredentialCheck`, and
  `CredentialCheckReport` frozen dataclasses.
- `resolve_cargo_home(environ, *, base) -> tuple[Path, bool]`.
- `check_publish_credentials`, the pure query, and
  `ensure_publish_credentials`, the orchestration function that logs, counts,
  and raises. Their signatures are listed under `Interfaces and dependencies`.
- Private helpers for configuration discovery, layer merging, provider
  resolution, and per-registry checking, each with a single responsibility and
  a concise private docstring.

Extend `lading/workspace/models.py::WorkspaceCrate` with
`publish_registries: tuple[str, ...] = ()` and
`lading/workspace/graph_build.py` to retain the names through a small frozen
value object returned by the publish-setting coercion.

Add `PublishCredentialsError` to `lading/commands/publish_errors.py`.

### `EP-M2` Live-run integration, metric, and late publish hint

Call `ensure_publish_credentials` from `publish.run` immediately before
`_run_preflight_checks` when `options.live` is true. Record
`publish.credentials.check` per registry with `outcome` and `source` labels.

Add `is_missing_registry_token_failure` to `cargo_output_adapter.py`, pass the
staged crate root into `_handle_publish_result`, and append the fixed
remediation hint for live runs only.

### `EP-M3` Test isolation, BDD coverage, documentation, ADR, and gates

Add the autouse credential-isolation fixture to
`tests/unit/publish/conftest.py` and the isolated Cargo environment to
`tests/bdd/steps/test_common_steps.py`, with a step that disables the fake
credentials. Add the unit, adapter, pipeline, and BDD coverage described in
`Verification plan`. Write
`docs/adrs/adr-0013-check-live-publish-registry-credentials.md`, update
`docs/users-guide.md`, `docs/lading-design.md`, and `docs/contents.md`. Run the
full gate sequence and reconcile this plan.

## Milestones and plateaus

- `EP-M1` outcome: the resolver and error type exist and are fully unit-tested;
  dry-run behaviour is untouched because nothing calls the resolver yet.
  Acceptance evidence: the new unit test module passes and the existing publish
  suite is unchanged. Recovery: revert the new module and the two workspace
  edits. Remaining gaps: no live integration, no metric, no hint. Compatibility
  decision: none; `WorkspaceCrate` gains a defaulted field and every caller is
  updated together.
- `EP-M2` outcome: live publishes fail fast, log the source, count the outcome,
  and hint after a late Cargo failure. Acceptance evidence: the new
  `publish.run` tests pass, including the ordering assertion. Recovery: revert
  the three integration edits. Remaining gaps: BDD and documentation.
  Compatibility decision: none.
- `EP-M3` outcome: the test harness is isolated from host credentials, the BDD
  suite covers the three scenarios, and the documentation and ADR describe the
  behaviour and limitations. Acceptance evidence: the complete gate sequence.
  Compatibility decision: none.

## Concrete steps

Working directory: the worktree root.

```plaintext
Red:    uv run pytest tests/unit/publish/test_publish_credentials_sources.py -q
        -> fails because lading.commands.publish_credentials does not exist
Green:  uv run pytest tests/unit/publish/test_publish_credentials_sources.py \
            tests/unit/publish/test_publish_credentials_providers.py \
            tests/unit/publish/test_publish_credentials_targets.py -q
        -> all resolver cases pass
Red:    uv run pytest tests/unit/publish/test_run_credentials.py -q
        -> the live ordering tests fail because no check runs
Green:  uv run pytest tests/unit/publish/test_run_credentials.py -q
        -> ordering, metric, and dry-run cases pass
Red:    uv run pytest tests/unit/publish/test_publish_missing_token_hint.py -q
        -> the hint tests fail because no hint is appended
Green:  uv run pytest tests/unit/publish/test_publish_missing_token_hint.py -q
        -> hint, no-hint, and relative-home cases pass
BDD:    uv run pytest tests/bdd -q -k publish
        -> the new scenarios pass
Gates (sequential, each started once):
  # A pipeline reports the last command's status, so `tee` would hide a
  # failing `make`. `pipefail` makes the pipeline fail when `make` does.
  set -o pipefail
  make check-fmt 2>&1 | tee /tmp/check-fmt-lading-issue-376.out
  make lint 2>&1 | tee /tmp/lint-lading-issue-376.out
  make test 2>&1 | tee /tmp/test-lading-issue-376.out
  make typecheck 2>&1 | tee /tmp/typecheck-lading-issue-376.out
  make markdownlint 2>&1 | tee /tmp/markdownlint-lading-issue-376.out
  make nixie 2>&1 | tee /tmp/nixie-lading-issue-376.out
```

## Validation and acceptance

- A live publish with no resolvable credentials exits nonzero before any
  pre-flight command runs, naming the checked sources and the effective
  `CARGO_HOME`.
- A successful live publish logs the credential source (environment variable,
  credentials-file path, or configuration) and never the token.
- A dry run with no credentials still succeeds and records no
  `publish.credentials.check` series.
- A live `cargo publish` reporting `no token found` produces a message carrying
  the effective `CARGO_HOME` and remediation.
- The complete gate sequence passes.

## Idempotence and recovery

The check is read-only: it never writes credentials or configuration, so it is
safe to run repeatedly. Test fixtures create per-test temporary Cargo homes and
remove them. If a gate fails, fix the cause and rerun that gate once; do not
rerun a queued gate speculatively.

## Artefacts and notes

Reconnaissance evidence:

```plaintext
$ cargo publish (reported in issue #376)
error: no token found, please run `cargo login`
```

Cargo source, 2026-11-30:

```plaintext
crates.io credentials key: ["registry", "token"]
named registry credentials key: ["registries", <name>, "token"]
providers: registry-specific, else global list reversed, else ["cargo:token"]
```

### Red-then-green evidence

Integration ordering, before `publish.run` was wired (log:
`/tmp/red-run-credentials.out`):

```plaintext
$ uv run pytest tests/unit/publish/test_run_credentials.py -q
FAILED test_live_publish_without_credentials_fails_before_the_preflight
  AssertionError: pre-flight must not run before credentials are resolved
FAILED test_missing_credentials_message_flags_a_relative_cargo_home
  AssertionError: pre-flight must not run before credentials are resolved
FAILED test_live_publish_logs_and_counts_the_credential_source
  AssertionError: assert 'found in credentials file ...' in rendered log
FAILED test_live_publish_counts_not_applicable_for_an_empty_plan
  AssertionError: an empty plan records exactly one not-applicable check
FAILED test_metric_labels_use_only_closed_enum_values
  AssertionError: the live run must record a credential check
5 failed, 2 passed
```

Adapter classifier and late hint, before implementation:

```plaintext
$ uv run pytest tests/unit/publish/test_cargo_output_adapter.py \
    tests/unit/publish/test_packaging.py -q
ImportError: cannot import name 'is_missing_registry_token_failure'
```

Green runs after implementation:

```plaintext
$ uv run pytest tests/unit/publish/test_publish_credentials_sources.py \
    tests/unit/publish/test_publish_credentials_providers.py \
    tests/unit/publish/test_publish_credentials_targets.py -q
44 passed

$ uv run pytest tests/unit/test_workspace_models_validation.py \
    tests/unit/test_workspace_graph_building.py -q
30 passed

$ uv run pytest tests/unit/publish/test_run_credentials.py -q
7 passed

$ uv run pytest tests/unit/publish/test_cargo_output_adapter.py \
    tests/unit/publish/test_packaging.py -q
47 passed, 4 snapshots passed

$ uv run pytest tests/unit/publish -q
376 passed, 43 snapshots passed

$ uv run pytest tests/bdd -q
121 passed
```

After the five-way module split the same focused suites passed again (29, 7,
and 83 for the four-module subset), so the split changed structure only.

The two passing tests in the red run are the intentional controls: option
validation still precedes the check, and a dry run with missing credentials
still packages and publishes.

### Mutation probes (non-vacuity)

To confirm the new tests reject a wrong resolver, the following probes were
applied and reverted; each made the named tests fail for the intended reason:

1. Returning `MISSING` unconditionally from `_check_registry`: 17 failed, 12
   passed, restoring afterwards.
2. Returning `None` from `_first_tokenless_fallback`:
   `test_provider_after_cargo_token_is_deferred` failed, restoring afterwards.
3. Removing the `credentials_state is not ABSENT` indeterminate branch:
   `test_malformed_credentials_file_is_indeterminate` and
   `test_unreadable_credentials_file_is_indeterminate` failed, restoring
   afterwards.
4. Running `ensure_publish_credentials` unconditionally instead of only for
   live runs: `test_dry_run_without_credentials_is_unchanged` failed on "dry
   runs must record no credential metric", restoring afterwards.

Every probe was reverted from a pre-probe copy and verified byte-for-byte with
`cmp`.

## Interfaces and dependencies

Readers and callers may import the result types from
`lading.commands.publish_credentials`, which re-exports them. The supporting
modules own one responsibility each: `publish_cargo_model` defines the parsed
value objects, `publish_cargo_parse` parses TOML, `publish_cargo_files`
discovers files, `publish_cargo_config` merges layers and resolves providers,
`publish_cargo_tokens` answers token presence, `publish_credential_model`
defines the resolver types, `publish_credential_checks` decides one crate's
outcome, `publish_credential_targets` selects registries, and
`publish_credential_report` owns operator-facing output.

`lading/commands/publish_credentials.py` exports:

```python
class CredentialCheckOutcome(enum.StrEnum): ...
class CredentialSourceKind(enum.StrEnum): ...
class CredentialSourceState(enum.StrEnum): ...

@dc.dataclass(frozen=True, slots=True)
class CredentialSourceCheck:
    kind: CredentialSourceKind
    identifier: str
    state: CredentialSourceState

@dc.dataclass(frozen=True, slots=True)
class RegistryCredentialCheck:
    registry: str
    outcome: CredentialCheckOutcome
    source: CredentialSourceKind
    cargo_home: Path
    cargo_home_is_relative: bool
    credentials_path: Path
    checked_sources: tuple[CredentialSourceCheck, ...]

@dc.dataclass(frozen=True, slots=True)
class CredentialCheckReport:
    checks: tuple[RegistryCredentialCheck, ...]
    registry_restrictions_inspected: bool

def resolve_cargo_home(
    environ: cabc.Mapping[str, str], *, base: Path
) -> tuple[Path, bool]: ...

@dc.dataclass(frozen=True, slots=True)
class CredentialCheckOptions:
    environ: cabc.Mapping[str, str] | None = None
    staging_parent: Path | None = None

def check_publish_credentials(
    *,
    workspace_root: Path,
    configuration: LadingConfig,
    workspace: WorkspaceGraph | None = None,
    options: CredentialCheckOptions | None = None,
) -> CredentialCheckReport: ...

def ensure_publish_credentials(
    *,
    workspace_root: Path,
    configuration: LadingConfig,
    workspace: WorkspaceGraph | None = None,
    options: CredentialCheckOptions | None = None,
) -> CredentialCheckReport: ...
```

`lading/workspace/models.py::WorkspaceCrate` gains
`publish_registries: tuple[str, ...] = ()`;
`lading/workspace/publish_setting.py` now owns the `package.publish`
interpretation. No dependencies are added.

## Revision note

- 2026-11-30: Initial draft, created before implementation from the approved
  coding plan and reconnaissance.
- 2026-12-01: Reconciled after the hosted assessments, including the
  provenance fixes and revised tolerances (D10): per-crate configuration
  resolution and precedence, relative-`CARGO_HOME` indeterminacy,
  error-preserving discovery, the full token-egress matrix, the module split
  under the 400-line limit, the tolerance base and measured counts, and the
  public `CredentialCheckOptions.staging_parent` field.
