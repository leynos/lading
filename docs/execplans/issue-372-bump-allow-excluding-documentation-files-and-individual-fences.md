# Allow excluding documentation files and individual fences from a bump

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: COMPLETE

Branch:
`issue-372-bump-allow-excluding-documentation-files-and-individual-fences`

Pull request: <https://github.com/leynos/lading/pull/433>

Issue: <https://github.com/leynos/lading/issues/372>

Roadmap item: §2.2, "Documentation and README Synchronization".

## Purpose / big picture

`[bump.documentation]` accepts `globs` and nothing else, so the only way to
keep a document out of the documentation pass is to leave it out of every glob.
A workspace that selects `docs/**/*.md` therefore rewrites historical migration
guides on every release. A workspace that lists documents individually keeps
those guides intact but silently stops bumping newly added documentation.

Issue #372 asks for two controls. First, an `exclude` glob list applied after
inclusion, so a workspace can select a documentation tree and then subtract
files such as `docs/*-migration-guide.md`. Second, a per-fence opt-out marker,
so a single before/after example inside a selected document keeps its original
version while the rest of the document is bumped.

After this change a configuration such as

```toml
[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
exclude = ["docs/*-migration-guide.md"]
```

keeps immediate migration guides out of the bump, and

````markdown
<!-- lading: no-bump -->
```toml
ortho_config = "0.9.0"
```
````

keeps that one TOML fence's source text unchanged. Existing configurations need
no change: `exclude` defaults to `[]`, and a document without a marker is
processed exactly as before.

## Conformance basis

- Upstream issue: `leynos/lading#372`, including the ortho-config migration
  guide reproducer and the proposed configuration and marker syntax.
- Repository requirements: `AGENTS.md` (test-first delivery, 400-line code file
  limit, quality gates, documentation maintenance, en-GB-oxendict spelling),
  `docs/documentation-style-guide.md` (tested examples and one migration guide
  per release), and `docs/developers-guide.md` (interpreter and gate
  conventions).
- Design references: `docs/lading-design.md` "Implementation notes (Step 2.2)"
  and `docs/users-guide.md` "[bump.documentation]".
- Confinement policy: `docs/adrs/adr-0012-confine-bump-write-targets.md` and
  `lading/utils/confinement/`. Exclusions use the same non-following glob
  expansion as inclusions.

Trace links:

```plaintext
ISSUE-372-REQ-exclude-key      -> EP-M1 -> tests/unit/test_documentation_config.py
ISSUE-372-REQ-exclude-subtract -> EP-M1 -> tests/unit/test_bump_docs_selection.py
ISSUE-372-REQ-marker-assoc     -> EP-M2 -> tests/unit/test_bump_docs_marker.py
ISSUE-372-REQ-marker-verbatim  -> EP-M2 -> tests/unit/test_bump_docs_marker.py
ISSUE-372-REQ-property         -> EP-M2 -> tests/unit/test_bump_docs_marker.py
ISSUE-372-REQ-cli              -> EP-M3 -> tests/bdd/features/cli.feature
ISSUE-372-REQ-docs             -> EP-M4 -> docs/users-guide.md,
                                            docs/lading-design.md,
                                            docs/v0-5-0-migration-guide.md,
                                            docs/roadmap.md
```

## Context and orientation

The documentation pass starts in `lading/commands/bump_prepare.py`
(`prepare_documentation`). It builds a `DocumentationUpdateRequest` and calls
`lading.commands.bump_docs.prepare_documentation_updates`, which expands
`documentation.globs` with `expand_confined_glob`, reads each selected file
through the plan builder, and calls
`bump_docs_fences.rewrite_markdown_toml_fences` on its text. The fence helpers
already live in `lading/commands/bump_docs_markdown.py`; the TOML snippet
policy lives in `lading/commands/bump_docs_fences.py`.

Configuration is a frozen `DocumentationConfig` in `lading/config.py` with one
field, `globs`. `BUMP_DOCUMENTATION_TOML_KEYS` gates unknown keys. Coercion uses
`lading.toml_coerce.string_tuple` through `lading.config_validation`.

`lading/commands/bump_docs_markdown.py` parses Markdown with
`MarkdownIt("commonmark")`, finds `fence` tokens whose info string names
`toml`, and splices either the original source lines or a re-rendered fence
into the output. `token.level` is the nesting depth: a top-level comment and
fence share level 0, and a comment and fence inside the same list item share
level 2. MarkdownIt emits no token for a blank line, so a blank line between a
comment and a fence does not interrupt a token run.

The bump plan builder sorts documentation writes by display path, so selection
order does not change the reported summary.

## Constraints

- `DocumentationConfig.globs` stays the first positional field. Adding
  `exclude` must not change `DocumentationConfig(("README.md",))`.
- `exclude` defaults to `()` and accepts a missing key, `None`, a bare string,
  and a sequence of strings. Order and duplicates are retained. Glob syntax is
  not validated at configuration load time.
- Exclusions are expanded with the same `expand_confined_glob` policy as
  inclusions: workspace-relative, non-following, regular files only, and an
  unmatched pattern is a no-op. A directory selector excludes nothing.
- The marker is `<!-- lading: no-bump -->`, matched case-sensitively with
  tolerance for whitespace inside the comment. A fence is protected only when
  the marker appears in the contiguous run of same-level `html_block` tokens
  immediately before it.
- A protected fence is copied from the original source lines. The snippet
  callback is not called for it, and it cannot set the document-level change
  flag.
- `exclude` and the marker affect documentation rewriting only. Workspace
  README adoption is unchanged and still copies a protected fence in its
  original form.
- No new runtime dependency.
- No code file may exceed 400 lines. The ExecPlan file is excluded from every
  size budget.
- Prose uses en-GB-oxendict ("-ize" / "-yse" / "-our") spelling.

## Tolerances (exception triggers)

- Scope: if the implementation needs more than 8 non-ExecPlan production or
  test files beyond those named here, stop and escalate.
- Interface: if `rewrite_markdown_toml_fences`, `update_toml_snippet_versions`,
  or `prepare_documentation_updates` must change a public signature or return
  type, stop and escalate.
- Behaviour: if a MarkdownIt token shape associates a marker across a heading,
  prose, another fence, or a container boundary in a way this plan does not
  describe, stop and escalate with the token transcript.
- Iterations: if a focused suite still fails after 3 fix attempts on one
  milestone, stop and escalate.

## Risks

- Token-level association could protect a fence the author did not intend if a
  future MarkdownIt version changes how HTML comments are grouped. The
  association helper reads only the documented `type`, `level`, and `content`
  fields, and unit tests pin the current shape.
- Exclusion expansion could reject a symlink or hard link that no included
  glob reaches. This is deliberate: the confinement preflight validates every
  configured write-target pattern before mutation. The migration guide records
  the stricter behaviour.
- Protected fences are reported as changed only when another fence in the same
  file changes. A document with only protected fences is not written and not
  listed. The users' guide states this.
- Creating a migration guide for an unreleased version assumes the next release
  boundary. If the release train changes, the guide can be renamed without
  changing behaviour.

## Progress

- [x] (2026-11-30) Create the branch ExecPlan and record the current code shape.
- [x] EP-M1: Add `exclude` to `DocumentationConfig` and subtract excluded
  targets after expansion. Commits `92953c7a`; gates green; CodeRabbit found no
  findings.
- [x] EP-M2: Add the `<!-- lading: no-bump -->` fence marker and verbatim
  preservation. Commits `2b554d44`, `d2a0e7fa`, `5067486d`; gates green;
  CodeRabbit findings on non-comment HTML and comment regex backtracking were
  fixed.
- [x] EP-M3: Prove the CLI workflow with BDD scenarios and `bump.run` coverage.
  Commit `ed8e3ac5`; all six gates green; CodeRabbit found no findings.
- [x] EP-M4: Update the users' guide, design notes, migration guide, roadmap,
  and contents index; run the documentation gates.
- [x] EP-M5: Run the complete commit gates and request CodeRabbit review. All
  six gates and hosted CI passed. The ExecPlan completeness assessment then
  required stronger protected-fence coverage, a stronger property test, and a
  file-size response; commit `364ea431` repairs those findings and all gates
  pass again. Its CRLF-preservation requirement was later reconciled with
  main's ADR-014 LF-normalization policy during the rebase: a protected fence
  keeps its source text apart from that disclosed normalization. The
  original-issue assessment repeated the property and size findings, which the
  same commit repairs, and asked for the narrower marker contract to be
  explicitly accepted, which is recorded above.
- [x] EP-M6: Publish the candidate. The branch is pushed and draft pull
  request #433 is open with hosted CI and CodeScene green. Merging after
  equilibrium is the separate delivery step described under `Delivery`, not an
  implementation milestone.

## Surprises & discoveries

- (2026-11-30) The issue's plan targeted `resolve_documentation_targets` and a
  399-line `bump_docs.py`. `main` has since split the fence helpers into
  `bump_docs_markdown.py`, `bump_docs_fences.py`, and
  `bump_docs_dependencies.py`, and replaced selection with
  `prepare_documentation_updates`. The exclusion work therefore lands in that
  function, and no fence-helper extraction is needed.
- (2026-11-30) `v0.4.0b1` is tagged and already contains
  `docs/v0-4-0-migration-guide.md`, so that guide is a published artefact. The
  new optional-adoption section belongs in a new guide for the next unreleased
  minor release, `docs/v0-5-0-migration-guide.md`.
- (2026-11-30) A plain `html_block` run is too broad: `<div>Separator</div>`
  between the marker and the fence is also an `html_block`, so the first
  implementation protected a fence across it. The run is now comment-only.
- (2026-11-30) A non-greedy `<!--.*?-->` still matches from the first opener to
  the last closer when the regex engine can choose a longer first comment.
  Forbidding `-->` inside the comment body makes each comment end at its first
  closer, so HTML between two comments breaks the block.
- (2026-11-30) `tests/unit/test_bump_documentation_updates.py` is already 468
  lines on `main`, so the combined `bump.run` scenario went into a new module
  rather than growing an oversized file.
- (2026-12-01) Main's #373 introduced LF normalization before the documentation
  rewrite and ADR-014 discloses it. The rebase aligned protected-fence
  preservation with that accepted policy: a protected fence keeps its source
  text, marker, indentation, and closer, while the file's line endings
  normalize to LF. A live CRLF test pins that boundary.
- (2026-11-30) The same assessment found the property test allowed zero
  protected fences and checked only slice membership. It now generates at least
  one protected fence, asserts the complete expected document, and a separate
  test proves the snippet callback is never invoked for a protected fence.
- (2026-11-30) The completeness assessment could not clear the whole plan while
  EP-M6 included the merge: readiness requires the whole-plan verdict before
  the merge, so a merge milestone makes that gate circular. The plan now
  separates publication (EP-M6) from delivery, which the PR workflow owns.
- (2026-11-30) The formal review required the prescribed migration-guide
  structure (impact table, numbered tasks, checklist, and common errors) and
  developers-guide documentation for the fence module, the exclusion selection,
  and the new test helpers. Both were documentation-only gaps.
- (2026-11-30) `lading/config.py` reached 402 lines and `test_config.py` grew
  from an already-oversized 490 lines. The config class docstring was condensed
  to 398 lines, the documentation configuration tests moved to their own
  module, and the lockfile test double moved to
  `tests/helpers/lockfile_stub.py` so `tests/unit/conftest.py` shrinks below
  its previous size.

## Decision log

- Use `expand_confined_glob` for `exclude` rather than `Path.glob`, because the
  former is the repository's confined, non-following policy and gives
  exclusions the same semantics as inclusions.
- Expand exclusions unconditionally, even when `globs` is empty. A configured
  exclusion pattern is still validated, matching the preflight requirement that
  every configured pattern is safe before mutation.
- Sort the documentation updates returned by
  `prepare_documentation_updates` by display path. The plan builder already
  sorts the report; sorting the preparation output makes the function's own
  contract deterministic and testable.
- Keep the marker regex `<!--\s*lading:\s*no-bump\s*-->`. It is
  case-sensitive, tolerates arbitrary whitespace inside the comment, and is
  defined once in `bump_docs_markdown.py`.
- Create `docs/v0-5-0-migration-guide.md` for the next unreleased minor
  release instead of editing the published 0.4.0 guide.
- Put the combined `bump.run` test in
  `tests/unit/test_bump_docs_exclusions_workflow.py` rather than extending
  `tests/unit/test_bump_documentation_updates.py`, which is already over the
  400-line code-file limit.
- Restrict marker association to comment-only `html_block` tokens after
  CodeRabbit showed that a non-comment HTML block was crossed. A comment must
  end at its first `-->`, so HTML between two comments is not treated as part
  of a comment.
- Keep the `exclude` and marker controls in the documentation stage only.
  README adoption is unchanged, as recorded in the users' guide and design
  notes.
- Keep main's line-ending policy unchanged: the documentation pass normalizes
  source to LF before rewriting, and the dry-run diff discloses a CRLF or CR
  normalization. A protected fence is copied from that normalized source rather
  than re-rendered, so its text, marker, indentation, and closer stay unchanged.
- Make marker protection opt-in at the shared fence scanner. The TOML pass
  enables it; the command pass leaves it off, so a marker cannot suppress a
  Cargo command rewrite in a configured language. The contract is documented in
  the developers guide and pinned by tests.
- Move the documentation configuration tests to
  `tests/unit/test_documentation_config.py` and extract the lockfile test
  double to `tests/helpers/lockfile_stub.py`. This meets the assessment's
  file-size concern without a broad refactor: `test_config.py` returns to its
  base size, `conftest.py` shrinks, and `lading/config.py` returns below 400
  lines.
- Accept the comment-only marker run in place of the Coding Plan's broader
  wording ("the `html_block` run directly before it"). The approved plan's
  EP-M2 contract already says that prose, a heading, other fences, and a
  container boundary break the association; a non-comment HTML block is other
  HTML and must break it as well, or a `<div>` separator could silently disable
  a bump. CodeRabbit's formal review of the marker implementation raised this
  exact case and required the comment-only rule. The module docstring, users'
  guide, migration guide, design notes, and marker tests record the narrower
  contract, so the Coding Plan's broader wording is superseded rather than
  unimplemented.
- Explicit exception to the 400-line guideline for pre-existing oversized
  files touched by this change. `lading/commands/bump_plan.py` is 507 lines at
  both the base and this head; `tests/unit/test_config.py` is 490 lines at both
  points; `tests/unit/conftest.py` falls from 473 to 443 lines. None grows in
  this change. `lading/config.py` grows from 384 to 398 lines and stays below
  the limit. Splitting these pre-existing files is unrelated infrastructure
  work, so it is deferred rather than folded into this issue. The property
  generator draws at least one protected and at least one unprotected fence, so
  every generated document is mixed.

## Outcomes & retrospective

The bump documentation pass now subtracts `[bump.documentation].exclude` after
the inclusion expansion, and a TOML fence preceded by
`<!-- lading: no-bump -->` is copied from the original source. The contract is
proved at three levels: configuration coercion and target selection, exact
Markdown rendering with a Hypothesis property, and the real CLI in live and
dry-run modes. Existing configurations are unchanged, and the users' guide,
design notes, migration guide, roadmap, and contents index record the new
behaviour and its README-adoption boundary.

The main lesson is that the marker association must be defined in terms of
comment tokens, not the `html_block` token type alone, because other HTML
blocks share that type. A second lesson is that a regex for a sequence of
comments needs each comment to stop at its first closer; otherwise the engine
can absorb intervening HTML into one long comment.

## Verification plan

The change introduces two invariants and one rendering contract.

1. Selection invariant: for every workspace and configuration, the set of
   documentation files prepared for rewriting is the inclusion expansion minus
   the exclusion expansion, with duplicates collapsed and display paths sorted.
   Verified with named pytest examples in
   `tests/unit/test_bump_docs_selection.py` over temporary workspaces covering
   immediate and nested migration guides, unmatched patterns, overlapping
   inclusions, directory-only exclusions, and sorted output. Non-vacuity: each
   example contains at least one included file and one excluded file, and the
   overlapping case asserts that the excluded path is absent while a sibling
   remains.

2. Protection invariant: for any Markdown text, a TOML fence preceded by a
   same-level run of HTML comment blocks containing the marker is copied from
   the source text after the pass's LF normalization, and the snippet callback
   is never invoked for it. Verified with complete-output pytest examples and a
   Hypothesis property test that generates mixed documents and asserts every
   protected source slice appears unchanged. Non-vacuity: the generated
   documents always contain at least one unprotected fence whose version
   differs from the target, so the change flag is exercised, and each example
   asserts an explicit expected output rather than only the absence of a marker.

3. Rendering contract: unprotected fences keep their existing reconstruction,
   line-ending normalization, indentation, and closing-marker behaviour.
   Verified by running the existing `tests/unit/test_bump_docs_fences.py` suite
   unchanged.

4. CLI contract: `lading bump` updates selected documentation, leaves excluded
   and protected content alone, lists only changed files, and writes nothing in
   dry-run mode. Verified by BDD scenarios in `tests/bdd/features/cli.feature`
   using the real CLI harness, and by `bump.run` tests with exact file contents
   and snapshot output.

External assumptions treated as axioms: MarkdownIt's CommonMark tokenization of
HTML comment blocks and fences, `tomlkit` parsing of the generated snippets,
and the repository's confinement helpers. Unit tests exercise the real
libraries, so a dependency upgrade that changes these shapes fails the suite.

## Milestones

### EP-M1: Documentation exclusions

End state: `[bump.documentation].exclude` loads with the same coercion as
`globs`, and `prepare_documentation_updates` subtracts excluded regular files
after inclusion. Existing configurations are unchanged.

Acceptance evidence: `tests/unit/test_documentation_config.py` proves order,
defaults, bare-string coercion, the exact indexed diagnostic, and continued
rejection of unrelated keys. `tests/unit/test_bump_docs_selection.py` proves
subtraction, unmatched patterns, overlap, directory-only patterns, and sorted
order.

Recovery path: revert the configuration and selection change together; the
feature is additive.

### EP-M2: Per-fence opt-out marker

End state: a same-level run of `html_block` tokens containing the marker before
a TOML fence protects that fence from rewriting and copies its original source.

Acceptance evidence: `tests/unit/test_bump_docs_marker.py` covers both fence
orders, marker stacking with `tested-example` in both orders, a blank-line gap,
prose and non-TOML fence breaks, marker text inside a fence body, tilde fences
with longer closers, missing final newlines, blockquote and list containers,
and protected-only documents. A Hypothesis property asserts unchanged protected
source text in mixed documents.

Recovery path: remove the marker helper and its selection check; unprotected
rewriting is unchanged.

### EP-M3: CLI behaviour

End state: `lading bump` respects exclusions and fence protection through the
real CLI, and dry runs report without writing.

Acceptance evidence: new `cli.feature` scenarios and BDD steps; `bump.run`
tests with exact contents and an updated Syrupy snapshot.

Recovery path: revert the scenarios and steps; the unit-level feature stands.

### EP-M4: Documentation

End state: the users' guide documents the key, the marker, and the README
adoption boundary; the design notes record subtraction, token-run association,
and verbatim copying; the migration guide records optional adoption; the
roadmap and contents index are current.

Acceptance evidence: `make markdownlint`, `make nixie`, and `make spelling`
pass.

Recovery path: revert the documentation commit; no runtime behaviour changes.

### EP-M5 and EP-M6: Gates, review, and publication

End state: all commit gates pass, CodeRabbit findings are cleared, the branch
is pushed, and a draft pull request is open with hosted CI and CodeScene green.

Acceptance evidence: `scrutineer` gate report with green formatting, lint,
typecheck, test, Markdown, and Mermaid results; CodeRabbit review output;
`gh pr view 433` showing an open draft at the accepted head.

### Delivery

Merging after review equilibrium is owned by the PR babysitting workflow. It is
a repository lifecycle action rather than an implementation milestone, so it
does not form part of this plan's completeness subject. The plan is complete
when the implementation, tests, documentation, gates, and published draft
candidate are complete; the merge follows the repository's review and
protection process.
