# 4.2.1 Stop `make fmt` manufacturing ATX headings from bare issue references

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: COMPLETE (implementation and documentation merged into the branch; PR
pending review)

Branch:
`issue-268-make-fmt-wraps-issue-252-so-252-starts-a-line-which-markdownlint-reads-as-a-heading`

Issue: [#268](https://github.com/leynos/lading/issues/268).

## Purpose / big picture

`make fmt` runs `mdtablefix --wrap`, then `markdownlint-cli2 --fix`. When a
prose paragraph carries a bare issue reference such as `(issue #252)` and the
formatter's line break falls immediately before the `#`, the next line begins
with `#252`. `markdownlint-cli2` reads that as an ATX heading with a missing
space, and its `MD018` autofix rewrites the line to `# 252)`, which is a real
heading. The paragraph's meaning changes for every renderer, and `markdownlint`
reports `MD022` and `MD026` on the manufactured heading.

Today the only guard is luck: `make check-fmt` runs mdtablefix ahead of the
Markdown linter, and the two disagree about what the text means. A contributor
who runs `make fmt` and commits the result silently reflows prose into a
heading. This plan removes the cause, adds a contract that fails if the shape
ever reappears, and writes the rule down where a contributor will read it.

After the change a contributor can run `make fmt` on any tracked Markdown and
get the same text back on a second run, with no manufactured headings, and a
regression that reintroduces the shape fails `make test` with a message naming
the file, line, and offending text.

## Context and orientation

`mdtablefix` 0.6.1 is the pinned formatter. `scripts/format_markdown.py` is the
PEP 723 wrapper `make fmt` and `make check-fmt` both invoke; it asks mdtablefix
for its own `--git --include-untracked --list-files` selection and drops the
two vendored cuprum guides. `Makefile` defines `fmt`, `check-fmt`,
`markdownlint`, and `spelling`. `.markdownlint-cli2.jsonc` is the canonical
linter configuration.

CI's `lint-test` job in `.github/workflows/ci.yml` already runs
`make check-fmt` (mdtablefix `--check`) before the pinned
`DavidAnson/markdownlint-cli2-action`. Markdown formatting *is* gated in CI, so
the ticket's premise that it is ungated is stale; the plan records that in the
developers' guide rather than adding a duplicate CI step.

The defect was reproduced in a throwaway directory: a paragraph whose
seventy-fifth column ends at `(issue`, followed by `#252)`, is broken by
mdtablefix so that `#252)` starts a line. `markdownlint-cli2 --fix` then
rewrites it to `# 252)`, and the document outline gains a heading.

The relevant test conventions are the pytest documentation contracts under
`tests/unit/` and the workflow contracts under `tests/workflow_contracts/`.
`tests/helpers/markdown_fence_scan.py` already implements CommonMark fence
detection, including list and block-quote containers, so the new detector reuses
`unmarked_fence_end` rather than reimplementing fence tracking.

The repository has no `memories/` directory and no `CRUSH.md`; the
`.markdownlint-cli2.jsonc` ignore list is written defensively for them.

## Constraints

Hard invariants. Violation requires escalation, not a workaround.

- The fix must not require a formatter option mdtablefix 0.6.1 does not have.
  It has none: `mdtablefix --help` exposes no hash-aware or no-break option,
  and a check of its release notes finds no such feature. The ticket's own
  fallback is a literal U+00A0, which is fragile because other tools treat it
  as whitespace. Content, not configuration, is the remedy.
- No new CI step. `lint-test` already gates Markdown formatting and linting;
  duplicating `make check-fmt` there would be redundant.
- Do not weaken `.markdownlint-cli2.jsonc`, `make markdownlint`, or the
  Markdownlint-action contract in
  `tests/workflow_contracts/test_coverage_ownership.py`.
- No per-file exemptions in the new detector. If a genuine heading trips it,
  widen the accepted shape instead.
- Do not change the versions the guide records: mdtablefix 0.6.1 minimum, CI
  0.6.1, `cargo binstall mdtablefix@0.6.1`.
- Do not retroactively edit completed execplans.

## Tolerances (exception triggers)

- Scope: if the change needs more than about 450 net lines of code and tests
  outside the execplan, stop and report. The detector is expected to be well
  under that.
- Files: no more than eight non-execplan files may change for the primary work.
- If the detector flags more than five genuine headings after the corpus sweep,
  stop and re-open the shape decision rather than adding exemptions.
- If a second `make fmt` still produces a diff after the fix, stop and record
  the cause before committing anything else.

## Risks

- The shape rule is the whole safety property. Too narrow and it misses the
  `# 252)).` defect; too wide and it misses `# 358 and open`, the exact shape
  the ticket names. The plan pins both positive and negative cases and
  validates against all 170 numbered headings currently in the tree.
- `.markdownlint-cli2.jsonc` ignores may drift from the detector's own
  exclusions. The detector reads the ignore list rather than restating it, so a
  change to the JSONC flows into the contract automatically.
- `make fmt`'s `markdownlint-cli2 --fix` stage is hazardous independently of
  this defect. The guide will say so; the plan does not attempt to make the
  autofix safe, only to remove the shape that triggers it.

## Traceability and architecture conformance

Conformance basis: issue #268; `docs/documentation-style-guide.md` heading
rules; `docs/developers-guide.md` §"Markdown linting"; the Markdown-formatting
contracts in `tests/workflow_contracts/`. No Terms of Reference or technical
design document governs this; the ticket is the upstream artefact.

Trace chain:

```plaintext
#268 task "configure the formatter so a # never lands at line start"
  -> EP-M1 rewrap the bare reference as a linked reference
  -> EP-M2 numeric-heading contract + formatting-gate contract
  -> EP-M3 developers'-guide rule and gate documentation
```

## Milestones

### EP-M1 Correct the content and prove the formatter is stable

Replace the one bare `(issue #252)` reference in `docs/lading-design.md` with a
linked reference, then prove with mdtablefix alone that a linked reference
survives both formatter stages without becoming a heading. Run `make fmt` and
confirm the only diff is the intended rewrap.

Acceptance: `git diff` shows the link change and nothing unrelated;
`mdtablefix --wrap --renumber --breaks --ellipsis --fences --check` on the
affected file exits 0; running the two formatter stages on a temporary file
containing a linked reference leaves it byte-identical and `markdownlint-cli2`
reports no heading diagnostics.

### EP-M2 Add the numeric-heading contract and the formatting-gate contract

Create `tests/helpers/markdown_numeric_headings.py` for the detection logic:
skip fenced code via `tests/helpers/markdown_fence_scan.py` while respecting
list containers, skip HTML comments and let a comment end with its quote, and
flag a digit-led ATX heading that either follows non-blank text or does not
match the numbered-section shape.

Create `tests/helpers/markdown_headings_files.py` for the file set: discover
tracked and non-ignored untracked Markdown, apply the
`.markdownlint-cli2.jsonc` ignores, and drop index entries with no file behind
them. Reading the JSONC ignore list rather than restating it keeps one source
of truth.

Split the tests the same way, under the 400-line ceiling:
`tests/unit/test_markdown_heading_shapes.py` for the detector and
`tests/unit/test_markdown_heading_files.py` for the file set and the
repository-wide scan. Together they cover the accepted shapes, the defect, the
ticket's `# 358 and open`, list-contained fences, HTML comments, block quotes,
list containers, and deleted index entries.

Create `tests/workflow_contracts/test_markdown_format_gate.py`: assert CI's
`lint-test` job runs `make check-fmt`, and that `make -n check-fmt` renders an
mdtablefix `--check` invocation with the five formatting rules and no
`--in-place`.

Acceptance: both modules collect and pass under `make test`; a temporary
reversion of one reference makes the detector fail with a `path:line:` message.
Each new behaviour is proved by putting the defect back: dropping comment
tracking, passing `0` instead of the list indentation, and keeping deleted
paths each fail exactly one test.

### EP-M3 Document the gate and the convention

Add a subsection to `docs/developers-guide.md` §"Markdown linting" recording
that CI enforces both stages, that `markdownlint-cli2 --fix` runs only under
`make fmt`, why the bare-hash wrap is hazardous, that mdtablefix has no
preventing option, and that issue and pull-request references in prose must be
links. Name the new contract and tell readers to run it under `make test`.

Acceptance: `make check-fmt`, `make markdownlint`, and `make lint` pass and the
prose reads correctly to a contributor with no prior context.

## Verification plan

Obligations and how each is discharged; the ordering mirrors the milestone
acceptance above.

Invariant V1: no tracked or non-ignored untracked Markdown file contains a
digit-led ATX heading that follows prose or lacks the numbered-section shape.
Method: the EP-M2 pytest contract, run as part of `make test`. Non-vacuity: the
contract asserts the discovered file set is non-empty and is demonstrated to
fail on a deliberately reverted `#252)` line.

Invariant V2: CI continues to run `make check-fmt`. Method: the EP-M2 workflow
contract asserts the `lint-test` job's `Check formatting` step runs
`make check-fmt`; the `make -n` assertion confirms the target still renders a
`--check` mdtablefix call with all five rules. Non-vacuity: the contract fails
if the step is removed or the rules list loses an entry.

Invariant V3: a linked reference survives mdtablefix and markdownlint without
change. Method: EP-M1's manual two-stage proof plus the detector's negative
case that a `[#252](…)` continuation line passes. Non-vacuity: the same proof
run on the bare form produces `# 252)`, so the passing result is not vacuous.

Assumption (axiom): mdtablefix 0.6.1's documented interface is as exercised
here; this plan does not verify the library's internals, only that the
repository's tracked content is stable under it.

## Progress

- [x] Reproduced the two-stage defect in a throwaway directory.
- [x] Verified mdtablefix 0.6.1 exposes no hash-aware wrap option.
- [x] Confirmed CI's `lint-test` already runs `make check-fmt`.
- [x] Swept all 170 numbered headings and validated the shape rule flags none.
- [x] EP-M1: rewrap the bare `(issue #252)` reference and prove formatter
      stability. Committed `335b77cd`.
- [x] EP-M2: add the numeric-heading and formatting-gate contracts. Committed
      `d78f1bf7`; `make test` ran 3254 passed, 31 skipped.
- [x] EP-M3: document the gate and the linked-reference convention in
      `docs/developers-guide.md`; `make check-fmt`, `make markdownlint`,
      `make lint`, `make typecheck`, and `make test` all pass.
- [x] EP-M2 revision after CodeRabbit review: split the 486-line test module
      into a scanner helper and a tests module, and fix four findings — HTML
      comments, list-contained fences, deleted index entries, and the 400-line
      limit. Committed as `Fix the numeric-heading contract's scanner`.
- [x] EP-M2 second review round: handle block-quote containers in three places
      (a bare `>` is the blank line above a heading, a heading inside a nested
      list item is relative to that item, and a comment cannot outlive its
      quote), treat backticks inside a comment as comment content, and prove
      the wrapper's `--include-untracked` selection directly against the real
      formatter.
- [x] EP-M2 third review round: key the comment state by its owning container
      (quote depth and list indentation), so a comment cannot outlive or cross
      into another container and the first line outside it is examined; use
      distinct, non-nesting fixture names in the selection proof; and correct
      the formatter-rule count from four to five in the guide and this plan.
- [x] EP-M2 fourth review round: cut the two helpers' complexity below
      CodeScene's thresholds (a regex JSONC tokenizer replaces the hand-rolled
      loop, and the scan loop splits into resume and predicate steps), which
      turned CodeScene green; add the public helpers' `Parameters` sections;
      and fix the plan's mdtablefix minimum to 0.6.1.
- [x] EP-M2 fifth review round: decide comment membership against the list
      state from *before* each line, so a list marker inside a comment cannot
      end it and an indented opener is recognized; require a heading-like word
      after a `)` section so `55) and more` is rejected; and correct the
      discovery docstring to say it selects lowercase `*.md` only.
- [x] EP-M2 sixth review round: track the list item that owns a comment, so a
      sibling item ends it and an outdent ends it; recognize a comment that
      opens on the list marker's line; commit a fence opener's list state so
      the line after the fence is read at the right column; and use `lstat` in
      discovery so an unreadable path fails rather than vanishing.
- [x] EP-M2 seventh review round: name the expectation in each assertion that
      had only the inspected value as its message, and assert the `make
      check-fmt` step and its job carry neither `continue-on-error` nor an
      `if:` condition, so the command text cannot stand in for a live gate.

## Surprises & discoveries

- The ticket says Markdown formatting is not gated in CI. It is: `lint-test`
  runs `make check-fmt` with mdtablefix `--check`. Only the linter's `--fix`
  mode is ungated, which is correct — a gate must not rewrite.
- mdtablefix 0.6.1 exposes no option to keep a `#` from starting a line.
- A linked reference begins with `[`, which neither mdtablefix wrapping nor
  the `MD018` autofix can turn into a heading.
- `markdownlint-cli2 --fix` is a convergence loop. On the manufactured
  `# 252)` line it inserted the missing space, then added the blank lines
  `MD022` demanded and stripped the trailing full stop `MD026` flagged, so one
  formatter run changes the paragraph in three ways. Preventing the shape is
  the only stable remedy.
- The worked example in the ticket, `issue #252`, sits in the design document
  rather than the developers' guide. Commit `40e57a80` (PR #271, 2026-09-15)
  had already rewrapped the guide's `(issue\n# 252)` occurrence into a link
  when it adopted the estate Markdown baseline, and that commit is also what
  wired `make check-fmt` into CI. The design document's bare reference was
  missed.

## Decision log

- Prefer linked references over `&nbsp;`. Rationale: a link is renderer-safe,
  matches the guide's existing style, and is stable under both formatter
  stages; U+00A0 is treated as whitespace by some tools and is invisible to
  readers of the source.
- Keep the existing `make check-fmt` CI gate and assert it with a contract
  rather than adding a CI step. Rationale: a second step is redundant and would
  drift.
- Write a pytest contract rather than a custom markdownlint rule. Rationale:
  the contract can express the contextual rule (follows prose, or wrong shape)
  that a stock lint configuration cannot, and it avoids adding a dependency on
  markdownlint's custom-rule API.
- Read `.markdownlint-cli2.jsonc` ignores instead of restating them. Rationale:
  one source of truth; the contract follows the config.

## Outcomes & retrospective

The fix is three pieces, each independently useful. The design document's one
bare reference is now a link, so `make fmt` leaves the paragraph alone. A
pytest contract rejects digit-led ATX headings that follow prose or lack the
numbered-section shape, over the same file set the linter reads. A workflow
contract holds the `make check-fmt` step and the recipe's `--check` invocation.
The guide now explains the two formatter stages and the linked-reference rule.

Verified against the live corpus: the sweep found 170 digit-led headings
outside fences, every one matching an accepted shape, so the detector flags
none. Reverting one reference by hand makes it fail with `path:line: text`, and
restoring it makes it pass. `make fmt` produces no diff on a second run.

Two lessons. First, a ticket's premise can be stale: Markdown formatting *was*
already gated, so the useful work was to hold the gate with a contract rather
than add a duplicate CI step. Second, `markdownlint-cli2 --fix` is a
convergence loop, not a single pass: given the manufactured `# 252)` it also
inserts the blank lines and strips the trailing full stop, so the damage grows.
That is why the shape must be prevented, not repaired after the fact.

## Revision note

Initial draft written after reproducing the defect and exhausting the
formatter-configuration options. Final revision after EP-M1 to EP-M3 landed,
carrying the verified corpus figures, commit ids, and gate results.
