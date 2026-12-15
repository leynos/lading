# Report version references the documentation pass leaves behind

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: IN PROGRESS

Branch:
`issue-452-bump-report-version-references-the-documentation-pass-leaves-behind`

Roadmap item: `2.2. Documentation and README Synchronization` in
`docs/roadmap.md` (new task closing issue #452).

## Purpose / big picture

`lading bump` rewrites version references inside documentation files selected by
`[bump.documentation].globs`. The rewrite is narrow by design: it edits
version strings inside TOML fences (and, when `command_languages` is
configured, inside Cargo commands). Everything else — release URLs, prose, YAML
and JSON fences that show tool output — is left alone, correctly, because a
mechanical rewrite of those shapes would corrupt history such as "the
v0.1.0-beta4 MSI installed to …".

The gap is the report, not the rewrite. After the pass, `lading bump` prints
`No documentation changes.`, which is true of TOML fences and false of the
document as a whole. Observed while bumping `leynos/netsuke` from `0.1.0-beta4`
to `0.1.0`:

```console
$ lading bump 0.1.0 --dry-run --diff
…
Documentation diff:
No documentation changes.
```

At that moment `README.md` and `docs/users-guide.md` held 27 references to
`0.1.0-beta4` between them. The reader is told the documentation is up to date
when 27 lines still need a human decision.

After this change, the same run reports the survivors, and the no-change
sentence says what was actually checked:

```console
$ lading bump 0.1.0 --dry-run --diff
Dry run; would update version to 0.1.0 in 1 manifest(s):
- Cargo.toml

Remaining references to 0.1.0-beta4 (review by hand):
- README.md:12
- README.md:40
- docs/users-guide.md:88

Documentation diff:
No TOML fence or Cargo command needed updating in 2 documentation file(s).
```

A reference a maintainer has consciously kept — a historical mention — is
acknowledged once by carrying the existing `<!-- lading: no-bump -->` marker on
that line or on the fence that holds it. A same-version rerun, which is the
natural way to check that a partly applied bump is complete, states whether the
documentation and lockfile stages still ran:

```console
$ lading bump 0.1.0
No manifest changes required; all versions already 0.1.0. Documentation pass
checked 2 file(s); lockfile regeneration skipped because no manifest changed.
```

Preserved behaviour: the rewrite itself, the confinement preflight, lockfile
regeneration, the `(documentation)` summary suffix, the dry-run/diff contract
from ADR-014, and the exit status of every existing path. This work closes
issue #452.

## Constraints

- Source-API compatibility is not required. `lading` is pre-1.0
  (`pyproject.toml` version `0.4.0b1`), and every changed symbol is
  application-internal. Callers change together; no aliases, facades, or
  deprecation shims are to be added.
- `bump_docs.prepare_documentation_updates` keeps its exported two-value
  `(ConfinedPath, str)` rows and its "omitted when unchanged" semantics. The
  private worker is free to change shape.
- `bump_manifests.render_manifest` keeps its `str | None` contract.
- Exact preview capture is preserved: a `DocumentationPreview` is recorded only
  while the plan holds a write for that path, keyed by filesystem identity, and
  its source is the text the rewrite consumed (issue #373 / ADR-014).
- Confinement and error propagation are unchanged: `UnsafeBumpTargetError`,
  `BumpTargetExaminationError`, and `BumpPreflightError` still escape
  preparation unchanged, and the preflight still runs before any mutation.
- No new configuration keys, command-line flags, dependencies, or persisted
  state. The advisory is always on.
- `--diff` still requires `--dry-run`.
- Every touched code file stays at or below 400 lines (`AGENTS.md`,
  `## Code style and structure`). `lading/commands/bump_docs_markdown.py` is
  already 427 lines, so touching it requires extracting the marker concern.
- Lint gates that shape the code: `ruff` with `max-args = 4`,
  `max-complexity = 8`, `max-locals = 10`; Pylint with `max-args = 5`,
  `max-module-lines = 800`; `DOC201`/`DOC501`/`DOC502` docstring checks; the
  `nose` duplication gate; `ty` typecheck; interrogate at 100%.
- Prose uses en-GB-oxendict spelling (`-ize`, `-yse`, `-our`). Markdown wraps
  at 80 columns, code blocks at 120, headings and tables unwrapped.
- Completed ExecPlans are historical and must not be edited.

## Tolerances (exception triggers)

Counting base is `git merge-base HEAD origin/main`; this plan file and all other
`docs/execplans/*.md` files are excluded from every count. Metrics are net
lines (additions minus deletions) per category.

Budget survey: comparable recent ExecPlans for this area are
`docs/execplans/issue-373-bump-show-what-dry-run-would-change-in-documentation-not-just-which-files.md`
and
`docs/execplans/issue-372-bump-allow-excluding-documentation-files-and-individual-fences.md`.
Both show that a bump-documentation feature lands as a small pure module plus
threading through `bump_docs` → `bump_prepare` → `bump_plan` → `bump_output`,
with the bulk of the churn in tests and snapshots. Neither required a budget
increase. This change adds two advisory inputs to that thread, so the code
budget is set slightly above those plans.

- Files: if more than 20 non-ExecPlan files change, stop and escalate.
- Code (production source under `lading/` plus test and helper modules):
  if net lines exceed 900, stop and escalate.
- Configuration: if net lines exceed 20, stop and escalate. No manifest,
  lockfile, or CI change is expected at all.
- Documentation: if net lines exceed 400 (excluding ExecPlans), stop and
  escalate.
- Interface: if a public API change beyond those named in
  `Interfaces and dependencies` is needed, stop and escalate.
- Dependencies: if any new dependency is needed, stop and escalate.
- Architecture: if the change requires the documentation stage to write files,
  to own lockfile policy, or to leave the confining `bump_prepare` boundary,
  stop and escalate.
- Iterations: if a gate still fails after 4 fix attempts, stop and escalate.
- Time: if a milestone exceeds 4 hours, stop and escalate.
- Ambiguity: if a previous version cannot be determined, or if two readings of
  the advisory format would produce materially different output, stop and
  present the options.

## Risks

- Risk: the "previous version" is unavailable when the workspace graph already
  reports the target version (for example, a manifest edited by hand before the
  bump). Severity: medium Likelihood: low Mitigation: derive the set from
  `WorkspaceGraph` crate versions captured before the bump and subtract the
  target; when the set is empty the advisory is silent, which is correct
  because there is no previous version to look for. Document the limitation.
- Risk: naive substring matching reports false positives such as `1.2.30`
  for previous version `1.2.3`, or misses a sentence-final `1.2.3.`. Severity:
  medium Likelihood: medium Mitigation: boundary-anchored regular expressions
  with explicit trailing-punctuation handling (see `Abstract model`) and a
  property test over line-shaped inputs.
- Risk: the advisory is noisy in repositories that deliberately quote old
  versions in prose, pushing maintainers to ignore it. Severity: medium
  Likelihood: medium Mitigation: honour the existing `<!-- lading: no-bump -->`
  marker per line and per fence; document the acknowledgement once in the
  users' guide.
- Risk: the rewritten no-change sentence breaks a downstream snapshot or a
  script that matches the old text. Severity: low Likelihood: high (snapshots
  will change by design) Mitigation: update only the snapshots that
  intentionally change, pair each with a semantic assertion, and record the
  wording change in the users' guide and CHANGELOG.
- Risk: line numbers refer to the proposed text, which a dry run does not
  write. Severity: low Likelihood: medium Mitigation: document that dry-run
  line numbers describe the after-bump file, matching what `--diff` already
  shows.

## Progress

- [x] (2026-12-14 00:00Z) Reconnaissance: traced the bump prepare/plan/report
      pipeline, the fence marker association, the output formatters, and the
      affected tests and snapshots.
- [x] (2026-12-14 01:10Z) `EP-M1` Advisory matcher and marker module
      extracted; unit and property tests green. `source_lines` moved to
      `lading/utils/text.py` to break a markdown/references import cycle.
- [x] (2026-12-14 02:40Z) `EP-M2` Documentation pass reports checked count
      and remaining references; plan and changes carry them. `LockfileStage`
      distinguishes a skip from a disabled configuration.
- [x] (2026-12-14 03:05Z) `EP-M3` Output rendering: advisory block, reworded
      no-diff and no-change messages; snapshots updated. A marker on its own
      line also exempts the line below it, discovered while validating the
      rendered output against a realistic README.
- [x] (2026-12-14 04:10Z) `EP-M4` BDD scenarios, documentation, ADR-018,
      ADR-014 amendment, CHANGELOG, roadmap, contents index.
- [x] (2026-12-14 05:00Z) Full gate sequence green locally: `make check-fmt`,
      `make lint`, `make test` (3281 passed, 31 skipped), `make typecheck`,
      `make markdownlint`, `make nixie`, `make spelling`; BDD and e2e 203
      passed. Draft PR
      [#457](https://github.com/leynos/lading/pull/457) opened.
- [x] (2026-12-14 08:10Z) Rebased onto `origin/main` (`7d6475fb`, the
      mapsplice roadmap reformat) and resolved the `docs/roadmap.md` conflict by
      adding the task as 2.2.4 and renumbering README handling to 2.2.5.
- [x] (2026-12-14 09:30Z) CodeRabbit review completed (13 findings) and every
      finding addressed: ADR-014 default-output amendment, ADR-018 rerun,
      transposition, and command-language limitations, the ExecPlan exemption
      model and `L-exempt` lemma, `source_lines` imported from its owner,
      token-passing to avoid a second parse, an explicit `REGENERATED` clause,
      the public `prepare_documentation_pass`, and four strengthened tests.
      CodeScene flagged new test duplication; both instances were shared into
      helpers and the delta is now clean. CodeScene and Gecko pass on the PR.
- [x] (2026-12-14 11:20Z) Second CodeRabbit round (9 inline findings) addressed:
      `documentation_checked` became `int | None` so a zero-file pass is
      disclosed while a caller that never ran the pass keeps the old sentence;
      the marker-only wording corrected in the CHANGELOG, users' guide, and
      ADR-014; the transposition, rerun, and hyphenated-tag limitations
      documented; new ADR references converted to numeric footnotes. All nine
      inline threads answered; reviews auto-paused after the commit limit and a
      resume was queued via `comenq`.
- [x] (2026-12-14 23:30Z) Rebased onto `origin/main` (`007e8bbe`, #451 member
      lockfiles and #268 make fmt). Weave auto-resolved the co-edited
      `BumpChanges`/`changes_from_plan`/`_run_pipeline` so main's `bypassed`
      lockfile reporting and this branch's advisory fields coexist. Full unit
      suite 2748 passed; all local gates green; CI green on `f27a2e82`.
- [ ] CodeRabbit review of `f27a2e82` completed; required checks green; merged.

## Surprises & discoveries

- Observation: an own-line marker did not exempt the paragraph beneath it, so a
  README written with `<!-- lading: no-bump -->` on its own line above a
  historical sentence still reported that sentence. Evidence: a temporary
  workspace showed `- README.md:14` for the line after a marker-only line.
  Impact: `_marker_lines` now also exempts the line immediately after a
  marker-only line, which matches how the fence convention is written. Decision
  D10 records it.
- Observation: the `sample workspace` BDD fixture rewrites `README.md` after a
  `Given the workspace file ... contains ...` step placed before it. Evidence:
  the first draft of the new scenarios lost its README content. Impact:
  documentation-content steps must follow the metadata fixture, or use the
  docstring form after it.
- Observation: `ty check lading` reports one diagnostic in
  `lading/utils/exception_redaction.py`, a file this work does not touch and
  which is unchanged from `origin/main`. Evidence:
  `git log -1 -- lading/utils/exception_redaction.py` and an empty
  `git diff origin/main --` for the file. Impact: record it as a pre-existing
  baseline finding; the touched modules typecheck cleanly.

- Observation: `bump_docs_markdown.py` is 427 lines, already above the 400-line
  guideline, and the marker association logic it owns is the only thing the new
  scanner needs from it. Evidence:
  `wc -l lading/commands/bump_docs_markdown.py`. Impact: the marker concern is
  extracted to its own module so both the fence renderer and the advisory
  scanner can use it without growing the already oversized file.
- Observation: `ruff` `PLR0913` counts keyword-only parameters toward
  `max-args = 4`, so a fifth parameter on `_format_result_message` would fail
  the gate. Evidence: a `ruff@0.16.10` probe on a five-parameter function
  reported `PLR0913 Too many arguments in function definition (5 > 4)`. Impact:
  the checked count travels inside `BumpChanges` rather than as a new parameter.
- Observation: lockfile regeneration is already skipped when no manifest
  changes (`bump_pipeline._plan_lockfiles` returns `None`), so a same-version
  rerun never touches lockfiles. Evidence: `lading/commands/bump_pipeline.py`
  `_plan_lockfiles`. Impact: the no-change message can state the skip factually
  without new discovery work, but it needs an explicit stage value to
  distinguish "skipped because unchanged" from "disabled by configuration".

## Decision log

- D1. Decision: the advisory scans the **proposed** text, not the source.
  Rationale: occurrences inside rewritten TOML fences are gone after the
  rewrite, so reporting them would be false. Survivors in the proposal are
  exactly what the pass leaves behind, and the proposal is what a reviewer sees
  after the bump and what `--diff` already renders. Line numbers therefore
  describe the after-bump file, including in a dry run; this is documented.
  Date/Author: 2026-12-14, implementation agent.
- D2. Decision: the set of "previous versions" is the distinct `version` of
  every non-excluded workspace crate in the pre-bump `WorkspaceGraph`, minus
  the target version. Rationale: the graph is already loaded, authoritative,
  and reflects the on-disk manifests before any rewrite. Deriving the previous
  version from the documentation text would miss files with no rewritable fence
  — the exact failure mode in issue #452. `bump.exclude`d crates keep their
  version, so their versions are not "previous". Date/Author: 2026-12-14,
  implementation agent.
- D3. Decision: extract `NO_BUMP_MARKER`, its pattern, the fence-protection
  association, and the new exempt-line query into
  `lading/commands/bump_docs_markers.py`; `bump_docs_markdown` re-exports
  `NO_BUMP_MARKER` and imports the protection check. Rationale: the 400-line
  guideline forbids growing the 427-line renderer, and the marker association
  is a cohesive concern ("is this region protected from rewriting?") used by
  two modules. Re-exporting keeps the established import path in tests working.
  Date/Author: 2026-12-14, implementation agent.
- D4. Decision: a line is exempt when it contains the `no-bump` marker, and a
  fence is exempt when the existing pre-fence comment association holds; every
  line inside a protected fence is exempt. Rationale: this gives historical
  prose a same-line acknowledgement and historical code a familiar fence-level
  one, while reusing the exact association rules the rewrite already applies.
  It avoids inventing a second, subtly different marker grammar. Date/Author:
  2026-12-14, implementation agent.
- D5. Decision: the advisory is always rendered, in live and dry runs, and also
  after the "no manifest changes" message; it is not gated on `--diff`.
  Rationale: the issue is that the tool gives no hint that anything is left to
  review; gating the hint behind a flag reproduces the problem. Date/Author:
  2026-12-14, implementation agent.
- D6. Decision: `LockfileStage` is a two-member enum (`SKIPPED`, `DISABLED`)
  plus `REGENERATED`, carried on `BumpChanges`, and the checked count is
  `BumpChanges.documentation_checked`. Rationale: these are reporting metadata,
  kept separate from write categories and per-category counters as the supplied
  coding plan requires. A `REGENERATED` member is reachable from
  `changes_from_plan` for a run whose lockfiles did change; only the no-change
  message cannot observe it. Date/Author: 2026-12-14, implementation agent.
- D7. Decision: the no-diff sentence is always
  `No TOML fence or Cargo command needed updating in N documentation file(s).`
  Rationale: the pass always at least scans TOML fences, and when
  `command_languages` is empty no Cargo command *could* need updating, so the
  sentence stays true without threading configuration into the renderer.
  Date/Author: 2026-12-14, implementation agent.
- D8. Decision: record the new behaviour in a new ADR (ADR-018) and add an
  `## Amendments` note to ADR-014 for the changed no-diff sentence. Rationale:
  ADR-014 is accepted and pins `No documentation changes.`; the style guide
  requires an amendment section rather than an edit when an accepted decision
  is corrected. The advisory itself is a new decision with its own trade-offs.
  Date/Author: 2026-12-14, implementation agent.
- D9. Decision: move `source_lines` from `bump_docs_markdown` to
  `lading/utils/text.py`, and re-export it from `bump_docs_markdown`.
  Rationale: the marker module needs `source_lines`, the renderer needs the
  marker module, and the renderer's `source_lines` created an import cycle. The
  extraction also matches the 400-line rule, because the renderer was 427 lines
  before this change. `utils.text` already owned the shared newline model.
  Date/Author: 2026-12-14, implementation agent.
- D10. Decision: a marker-only line also exempts the line immediately after it.
  Rationale: the documented fence convention writes the marker on its own line,
  so requiring the marker to share a line with prose would make the advisory
  unusable for exactly the historical paragraphs it exists to acknowledge.
  Exempting one line, not a block, keeps the acknowledgement explicit. The
  alternative — requiring an inline marker on every historical line — was
  rejected because it rewrites the prose a maintainer is trying to preserve.
  Date/Author: 2026-12-14, implementation agent.

## Outcomes & retrospective

Pending. The supplied issue text includes an approved Coding Plan (three
tasks), which is treated as the direction for this work; this document
elaborates it rather than replacing it.

## Context and orientation

`lading` is a Python 3.14 command-line tool that automates version bumps and
crates.io publication for Rust Cargo workspaces. Tests are pytest, pytest-bdd,
Hypothesis, and syrupy; gates are `make check-fmt`, `make lint`, `make test`,
`make typecheck`, `make markdownlint`, `make nixie`, `make spelling`, and
`make crosscheck` where applicable.

The bump workflow is prepare-then-commit:

- `lading/commands/bump.py` owns `BumpOptions`, `run`, and
  `_initialize_bump_context`, which loads configuration and the
  `WorkspaceGraph` and builds `_BumpContext`.
- `lading/commands/bump_pipeline.py` (`_run_pipeline`, `_prepare_plan`) builds
  the complete plan, commits it only on a live run, then regenerates lockfiles,
  and finally projects a `BumpChanges`.
- `lading/commands/bump_prepare.py` (`prepare_manifests`,
  `prepare_documentation`, `prepare_readmes`) computes proposed contents into a
  `PlanBuilder`.
- `lading/commands/bump_docs.py` expands confined documentation globs and owns
  the rewrite pass. `prepare_documentation_updates` returns
  `(ConfinedPath, proposed)` for changed files only;
  `_prepare_documentation_updates_with_sources` also returns the source text.
- `lading/commands/bump_docs_fences.py` and `bump_docs_dependencies.py` own the
  TOML fence policy. `lading/commands/bump_commands.py` owns the Cargo command
  pass.
- `lading/commands/bump_docs_markdown.py` owns fence discovery and rendering
  with `markdown-it-py`, and the `<!-- lading: no-bump -->` association
  (`_is_fence_protected`, `_NO_BUMP_MARKER_PATTERN`, `source_lines`).
- `lading/commands/bump_plan.py` owns `BumpPlan`, `PlannedWrite`,
  `WriteCategory`, `commit_plan`, and `changes_from_plan`;
  `bump_plan_builder.py` owns `PlanBuilder`.
- `lading/commands/bump_preview.py` owns `DocumentationPreview`.
- `lading/commands/bump_output.py` is the sole owner of `BumpChanges` and bump
  result formatting (`_format_result_message`, `_format_no_changes_message`,
  `_format_manifest_path`).
- `lading/commands/bump_diff.py` owns `format_documentation_diff`.
- `lading/workspace/models.py` owns `WorkspaceGraph` and `WorkspaceCrate`,
  whose `version` field records the on-disk version at load time.

Relevant gate commands and their logs (run from the repository root, with
`tee`):

```plaintext
make check-fmt  2>&1 | tee /tmp/check-fmt-lading-issue-452.out
make lint       2>&1 | tee /tmp/lint-lading-issue-452.out
make test       2>&1 | tee /tmp/test-lading-issue-452.out
make typecheck  2>&1 | tee /tmp/typecheck-lading-issue-452.out
make markdownlint 2>&1 | tee /tmp/markdownlint-lading-issue-452.out
```

Baseline: HEAD is `6cc0fda3` (`origin/main` at the time of writing). No
pre-existing local failures were observed to be relevant; a fresh
`uv sync --group dev` was required in this worktree.

## Conformance basis

Upstream artefacts: `docs/lading-design.md` (bump implementation notes, Steps
2.1 and 2.2), `docs/adrs/adr-0014-show-documentation-rewrite-diffs.md`
(Accepted 2026-11-27), `docs/adrs/adr-0012-confine-bump-write-targets.md`,
`docs/users-guide.md`, `docs/developers-guide.md`, and issue #452.

Named requirements derived from the issue:

- `REQ-advisory`: after the documentation pass, each selected file is scanned
  for the previous version string, bare and `v`-prefixed, outside fences the
  rewrite already changed; survivors are listed as `path:line` under
  `Remaining references to <version> (review by hand):`, in live and dry runs.
- `REQ-marker`: a fence or line carrying `<!-- lading: no-bump -->` is excluded
  from the advisory.
- `REQ-nochange`: the no-diff text says what was checked and how many files
  were examined.
- `REQ-rerun`: the same-version no-change message states whether the
  documentation and lockfile stages ran.
- `REQ-preserve`: the rewrite, preflight, previews, lockfile regeneration, and
  existing reporting are unchanged.

Trace links:

```plaintext
REQ-advisory -> EP-M1 (matcher) -> EP-M2 (pass) -> EP-M3 (render)
             -> tests/unit/test_bump_docs_references.py
             -> tests/bdd/features/bump.feature "reports references left behind"
REQ-marker   -> EP-M1 -> tests/unit/test_bump_docs_references.py
             -> tests/bdd/features/bump.feature "no-bump marker silences"
REQ-nochange -> EP-M3 -> tests/unit/test_bump_diff.py
             -> tests/e2e/test_users_guide_example.py (unchanged example)
REQ-rerun    -> EP-M3 -> tests/unit/test_bump_output_formatting.py
             -> tests/bdd/features/bump.feature "same-version rerun"
REQ-preserve -> EP-M2, EP-M3 -> existing bump suites and snapshots
```

## Verification plan

### Abstract model

For one selected documentation file the pass produces a proposal `P` (the
source text after the TOML and command rewrites). Let `V` be the finite set of
previous versions and `X` the set of 0-based line indices the marker exempts:

- every index whose line text contains the marker;
- every index immediately after a marker-only line; and
- every index inside a fence whose pre-fence comment run contains the marker.

The scanner returns the ordered set

```plaintext
R = { (i, v) : i in lines(P), i not in X, v in V, line(P, i) matches v }
```

where `matches` is a boundary-anchored search. Reported line numbers are
`i + 1`. Preconditions: `V` contains no empty string and no version equals the
target. Malformed input cannot occur — versions are validated by the CLI and
text is arbitrary UTF-8 — so there is no failure mode; unmatched text simply
yields no hits.

### Invariants and lemmas

- `INV-sound`: every reported `(line, version)` names a line whose text
  contains that version as a version-shaped token, and the line is not exempt.
- `INV-complete` (within the scanner's scope): every non-exempt line that
  contains `v` or `V`-shaped `version` is reported once per matching version.
- `INV-order`: output is sorted by `(line, version)` with duplicates removed,
  independent of the order of `V`.
- `INV-pure`: the scanner is a pure function of `(text, V)`; repeated calls
  agree, and it performs no I/O.
- `INV-preserve`: files whose only changes are rewritten fences still produce
  the same previews, proposals, and summary categories as before.

`L-exempt`: every fence the rewrite protects is inside `X`, so a protected
fence is never reported. The converse does not hold and is not required: a
prose line can be exempt from the advisory without being protected from
rewriting, because the marker's advisory form is broader than its rewrite form.
`L-count`: `documentation_checked` equals the number of selected files, which
is the number of files read, independent of how many changed.

### Axioms (trusted, not verified here)

- `AXIOM-markdownit`: `markdown-it-py` assigns `token.map` line ranges in
  half-open 0-based form and yields comment-only `html_block` tokens for
  `<!-- … -->` at the same nesting level. This is the existing rewrite's
  assumption, exercised by `tests/unit/test_bump_docs_marker.py`.
- `AXIOM-semver`: `WorkspaceCrate.version` is the exact manifest version string
  for a crate at the time the graph was loaded.
- `AXIOM-filesystem`: `Path.read_text`/`write_bytes` and `Path.stat` behave as
  documented; existing tests already treat these as axiomatic.

### Methods per obligation

- Obligation: `INV-sound`, `INV-order`.
  Method: parameterized pytest over a truth table of line shapes (bare,
  `v`-prefixed, URL, YAML, JSON, sentence-final period, longer version,
  hyphenated word). Artefact: `tests/unit/test_bump_docs_references.py`.
  Evidence: cases fail before the implementation with `ImportError`/`NameError`
  and pass after. Non-vacuity: the table includes at least one hit and one
  non-hit per boundary class, so a scanner that always returns empty and one
  that always returns everything both fail.
- Obligation: `INV-sound`, `INV-complete`, `INV-order` over generated text.
  Method: Hypothesis property test generating text from an alphabet that
  includes digits, dots, hyphens, `v`, and newlines, plus a generated previous
  version; assert every reported line contains the version, is not exempt, and
  that the result is sorted, unique, and independent of `V`'s iteration order.
  Artefact: `tests/unit/test_bump_docs_references_properties.py`. Evidence: the
  property fails against a deliberately unanchored matcher (negative control,
  applied and reverted during development) and passes after. Non-vacuity: a
  companion strategy forces at least one embedded version per example so the
  property is not vacuous on empty documents.
- Obligation: `L-exempt`.
  Method: named pytest examples using the existing marker fixtures. Artefact:
  `tests/unit/test_bump_docs_markers.py` (extraction) plus reference tests.
  Evidence: a fence with the marker, a prose line carrying the marker, and a
  fence without the marker, in one document. Non-vacuity: the unmarked fence in
  the same document must be reported, so an implementation that exempts
  everything fails.
- Obligation: `INV-preserve`, `L-count`.
  Method: existing preview, diff, and plan tests, extended with assertions on
  the checked count. Artefact: `tests/unit/test_bump_documentation_previews.py`,
  `tests/unit/test_bump_docs_selection.py`,
  `tests/unit/test_bump_plan_reporting.py`. Evidence: snapshots change only
  where the message wording intentionally changes. Non-vacuity: a test selects
  two files where only one changes and asserts `checked == 2` and one preview.
- Obligation: user-visible workflow (`REQ-advisory`, `REQ-marker`,
  `REQ-rerun`). Method: pytest-bdd scenarios through the real CLI. Artefact:
  `tests/bdd/features/bump.feature` and step modules. Evidence: scenario fails
  before implementation (step undefined / assertion) and passes after.
  Non-vacuity: each scenario asserts both a present line and an absent one.

### Formal verification decision

No model checking or formal proof is needed. The change is deterministic text
reporting over a finite line set with no concurrency, no arithmetic, and no
persistent format. Property tests over generated text plus the BDD workflow
give proportionate confidence. CrossHair continues to cover the two existing
pure helpers; no new contract is introduced there. Recorded in D-log by virtue
of this section.

### Suggested BDD features

Adopted into `tests/bdd/features/bump.feature`:

```gherkin
Scenario: Bump reports documentation references left behind
  Given a workspace directory with configuration
  And cargo metadata describes a sample workspace
  And the workspace file "README.md" contains "# Alpha v0.1.0\n\nSee https://example.test/releases/tag/v0.1.0\n"
  And bump.documentation.globs contains "README.md"
  When I invoke lading bump 1.2.3 with that workspace using --dry-run
  Then the CLI output contains "Remaining references to 0.1.0 (review by hand):"
  And the CLI output contains "- README.md:1"
  And the CLI output contains "- README.md:3"

Scenario: A no-bump marker silences a historical reference
  Given a workspace directory with configuration
  And cargo metadata describes a sample workspace
  And the workspace file "README.md" contains "<!-- lading: no-bump --> The v0.1.0 MSI installed.\n\nStill v0.1.0 here.\n"
  And bump.documentation.globs contains "README.md"
  When I invoke lading bump 1.2.3 with that workspace using --dry-run
  Then the CLI output contains "- README.md:3"
  And the CLI output does not contain "- README.md:1"

Scenario: A same-version rerun states which stages ran
  Given a workspace directory with configuration
  And cargo metadata describes a sample workspace
  And the workspace manifests record version "1.2.3"
  And the crate "alpha" README already matches the workspace README
  When I invoke lading bump 1.2.3 with that workspace
  Then the CLI output contains "Documentation pass checked"
  And the CLI output contains "lockfile regeneration"
```

## Plan of work

### `EP-M1` Advisory matcher and marker module

Extract the marker concern into `lading/commands/bump_docs_markers.py`,
exporting `NO_BUMP_MARKER`, `is_fence_protected(tokens, fence_index)`,
`contains_no_bump_marker(text)`, and
`exempt_line_numbers(markdown_text) -> frozenset[int]`. Delete those
definitions from `bump_docs_markdown.py`, import what it needs, and re-export
`NO_BUMP_MARKER` there so established imports keep working.

Add `lading/commands/bump_docs_references.py` with
`LineReference(line, version)` and
`remaining_references(markdown_text,
previous_versions) -> tuple[LineReference, …]`,
built on `source_lines` and `exempt_line_numbers`. The matcher compiles one
boundary-anchored pattern per version and reports at most one hit per
`(line, version)`.

Red/green: write the truth-table and property tests first; they fail on the
missing module, then pass.

### `EP-M2` Documentation pass reports the count and the survivors

In `lading/commands/bump_docs.py`:

- add `previous_versions: tuple[str, ...]` to `DocumentationUpdateRequest`;
- add `DocumentationUpdate(path, source, proposed, changed)` and
  `DocumentationPass(updates, remaining, checked)` as frozen records;
- change `_prepare_documentation_updates_with_sources` to return a
  `DocumentationPass` holding one `DocumentationUpdate` per **selected** file
  (sorted by display path) and the advisory hits for the whole selection;
- keep `prepare_documentation_updates` projecting changed rows to
  `(path, proposed)`.

Add `RemainingReference(path, line, version)` to `bump_preview.py` (runtime
`Path` import, same CrossHair rationale as `DocumentationPreview`).

In `lading/commands/bump_prepare.py`, `prepare_documentation` computes
`previous_versions` from `context.workspace.crates` minus `context.excluded`
and minus the target, calls the worker once, keeps the exact-preview rule, and
returns the count and survivors. `_prepare_plan` passes both to
`PlanBuilder.build`.

In `lading/commands/bump_plan_builder.py` and `bump_plan.py`, carry
`documentation_checked: int` and
`remaining_references: tuple[RemainingReference, ...]` on `BumpPlan`;
`changes_from_plan` copies them onto `BumpChanges` and accepts a
`lockfile_stage` argument.

In `lading/commands/bump_pipeline.py`, compute the stage:

- `DISABLED` when `context.base_options.rebuild_lockfiles is not True`;
- `SKIPPED` when regeneration is enabled but `plan.lockfiles is None`;
- `REGENERATED` otherwise.

### `EP-M3` Output rendering

In `lading/commands/bump_output.py`:

- add `LockfileStage`, and the `documentation_checked`,
  `remaining_references`, and `lockfile_stage` fields to `BumpChanges`;
- add `_format_remaining_references(changes, workspace_root)` returning the
  advisory lines (empty when there are no survivors), grouped by version in
  sorted order, each group headed
  `Remaining references to <version> (review by hand):` and followed by
  `- <relative path>:<line>`;
- append those lines, prefixed by one blank line, to the summary in **both**
  the changed and no-change branches;
- extend `_format_no_changes_message` to append
  ` Documentation pass checked N file(s); ` plus
  `lockfile regeneration skipped because no manifest changed.` or
  `lockfile regeneration is disabled.`

In `lading/commands/bump_diff.py`, add a required keyword-only `checked: int` to
`format_documentation_diff` and render
`No TOML fence or Cargo command needed updating in {checked} documentation file(s).`
when nothing differs. Update the two doctest examples and every caller.

Update only the snapshots that intentionally change:
`tests/unit/__snapshots__/test_bump_manifest_updates.ambr` (no-change text).

### `EP-M4` Behavioural coverage and documentation

Add the scenarios above to `tests/bdd/features/bump.feature` with steps
`the CLI output contains "…"` and `the CLI output does not contain "…"` in
`tests/bdd/steps/bump_output_steps.py`.

Documentation:

- `docs/users-guide.md`: the advisory, the marker acknowledgement, the dry-run
  line-number caveat, and the new no-change wording; update the configuration
  reference text that describes the documentation pass.
- `docs/developers-guide.md`: module ownership for `bump_docs_markers`,
  `bump_docs_references`, the new pass records, and the plan/report fields.
- `docs/lading-design.md`: implementation notes for the advisory.
- `docs/adrs/adr-0018-report-documentation-references-left-behind.md`: new
  decision; amend ADR-014's no-diff sentence with an `## Amendments` section.
- `docs/contents.md`: register ADR-018 and this ExecPlan.
- `docs/roadmap.md`: a checked task under 2.2 closing #452.
- `CHANGELOG.md`: an `### Added` entry under `[Unreleased]`.

## Concrete steps

Working directory: the worktree root.

```plaintext
Red (matcher):  uv run pytest tests/unit/test_bump_docs_references.py -q
                -> collection error: no module named bump_docs_references
Green (matcher): same command -> N passed
Red (pass):     uv run pytest tests/unit/test_bump_documentation_previews.py -q
                -> assertion failure on the missing checked count
Green (pass):   same command -> N passed
Red (render):   uv run pytest tests/unit/test_bump_output_formatting.py -q
                -> assertion failure on the old no-change text
Green (render): same command -> N passed
Red/Green (BDD): uv run pytest tests/bdd -q -k "references or rerun or marker"
Refactor:       uv run pytest tests/unit tests/bdd -q
```

Gate sequence, in order, each piped through `tee` with `pipefail`:

```plaintext
make check-fmt
make lint
make test
make typecheck
make markdownlint
make nixie
make spelling
```

## Validation and acceptance

- `lading bump 0.1.0 --dry-run --diff` in a workspace whose manifests record
  `0.1.0-beta4` and whose `README.md` mentions `v0.1.0-beta4` in prose prints
  the `Remaining references to 0.1.0-beta4 (review by hand):` block and exits 0
  without writing.
- A prose line prefixed with `<!-- lading: no-bump -->` is absent from the
  block; a protected fence's body lines are absent; an unmarked fence's
  leftover version still appears.
- `--diff` with no rewritable fence prints
  `No TOML fence or Cargo command needed updating in <N> documentation file(s).`
- A same-version rerun prints the documentation count and the lockfile stage,
  equally for live and dry runs.
- `make test` passes, including the new unit, property, and BDD cases; the new
  tests fail before their milestone's implementation and pass after.
- `make check-fmt`, `make lint`, `make typecheck`, `make markdownlint`,
  `make nixie`, and `make spelling` all pass.

Quality method: run the gate sequence above, then request
`coderabbit review --agent` and clear every finding before the next milestone.

## Idempotence and recovery

Every step is re-runnable. Tests write only under pytest temporary directories.
Snapshot updates use `--snapshot-update` on the specific affected test module
and are reviewed line by line before committing. If a snapshot change is
unwanted, `git checkout -- <snapshot>` restores it. No migration or cleanup is
required; no persisted state is introduced.

## Artefacts and notes

Reconnaissance transcript (HEAD `6cc0fda3`):

```plaintext
ruff check (probe) -> PLR0913 Too many arguments in function definition (5 > 4)
wc -l lading/commands/bump_docs_markdown.py -> 427
```

## Interfaces and dependencies

New public surface, all application-internal:

```python
# lading/commands/bump_docs_markers.py
NO_BUMP_MARKER: Final[str]
def is_fence_protected(tokens: cabc.Sequence[Token], fence_index: int) -> bool: ...
def contains_no_bump_marker(text: str) -> bool: ...
def exempt_line_numbers(markdown_text: str) -> frozenset[int]: ...

# lading/commands/bump_docs_references.py
@dc.dataclass(frozen=True, slots=True)
class LineReference:
    line: int      # 1-based
    version: str

def remaining_references(
    markdown_text: str,
    previous_versions: cabc.Iterable[str],
) -> tuple[LineReference, ...]: ...

# lading/commands/bump_preview.py
@dc.dataclass(frozen=True, slots=True)
class RemainingReference:
    path: Path
    line: int
    version: str

# lading/commands/bump_docs.py
@dc.dataclass(frozen=True, slots=True)
class DocumentationUpdate:
    path: ConfinedPath
    source: str
    proposed: str
    changed: bool

@dc.dataclass(frozen=True, slots=True)
class DocumentationPass:
    updates: tuple[DocumentationUpdate, ...]
    remaining: tuple[RemainingReference, ...]
    checked: int

# lading/commands/bump_output.py
class LockfileStage(enum.Enum):
    REGENERATED = enum.auto()
    SKIPPED = enum.auto()
    DISABLED = enum.auto()

@dc.dataclass(frozen=True, slots=True)
class BumpChanges:
    manifests: cabc.Sequence[Path] = ()
    documents: cabc.Sequence[Path] = ()
    lockfiles: cabc.Sequence[Path] = ()
    transposed_readmes: cabc.Sequence[Path] = ()
    document_previews: cabc.Sequence[DocumentationPreview] = ()
    documentation_checked: int | None = None
    remaining_references: cabc.Sequence[RemainingReference] = ()
    lockfile_stage: LockfileStage = LockfileStage.DISABLED

# lading/commands/bump_diff.py
def format_documentation_diff(
    previews: cabc.Sequence[DocumentationPreview],
    workspace_root: Path,
    *,
    checked: int,
) -> str: ...
```

Reuse, not re-implementation: `bump_docs_markdown.source_lines` for line
splitting, `bump_output._format_manifest_path` for relative paths,
`bump_preview` for stage/output records, and `MarkdownIt("commonmark")` for
token maps. Re-parsing Markdown in a second way, or re-deriving marker
association outside `bump_docs_markers`, would violate this policy.

Dependencies: none added. `markdown-it-py`, `tomlkit`, `msgspec`, `dataclasses`,
`re`, and `collections.abc` are already used in these modules.

## Revision note

- 2026-12-14: Initial draft, derived from issue #452 and its supplied Coding
  Plan, after reconnaissance of the bump pipeline at `6cc0fda3`.
- 2026-12-14: EP-M1 complete. `source_lines` moved to `lading/utils/text.py`
  (decision D9) to break an import cycle and to keep the fence renderer under
  400 lines. The marker association now lives in `bump_docs_markers`; the
  previous-version matcher lives in `bump_docs_references`. Remaining
  milestones are unchanged.
