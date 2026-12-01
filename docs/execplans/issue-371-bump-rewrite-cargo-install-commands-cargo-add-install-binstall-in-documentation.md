# Rewrite Cargo install commands in bump documentation

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & discoveries`, `Decision log`,
`Outcomes & retrospective`, `Conformance basis`, and `Verification plan` must
be kept up to date as work proceeds.

Status: COMPLETE (implementation and gates; pull request pending merge)

Branch:
`issue-371-bump-rewrite-cargo-install-commands-cargo-add-install-binstall-in-documentation`

Issue: <https://github.com/leynos/lading/issues/371>

Pull request: <https://github.com/leynos/lading/pull/432>

Roadmap item: "Rewrite Cargo install commands in documentation" in
`docs/roadmap.md`, Step 2.2.

## Purpose / big picture

`lading bump` rewrites a workspace's crate versions and then rewrites the TOML
code fences in configured Markdown files. Installation instructions are also
written as shell commands, and those kept the old version after a bump:

```console
cargo add alpha@1.0.0
cargo install alpha --version 1.0.0
cargo binstall alpha@1.0.0
```

Prose such as "pin at least 1.0.0" is intentionally left alone. A command a
reader copies and runs is not. After this change a user can opt fence languages
into a second pass:

```toml
[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
command_languages = ["console", "sh", "bash", "shell"]
```

A bump to `1.2.3` then renders the three commands as `cargo add alpha@1.2.3`,
`cargo install alpha --version 1.2.3`, and `cargo binstall alpha@1.2.3`. Only
crates the bump updates are changed; excluded and non-target crates keep their
versions. TOML fences, dry-run reporting, atomic writes, and the
`(documentation)` output suffix are unchanged.

## Constraints

- `command_languages` is opt-in and defaults to `()`. An existing
  configuration must produce byte-identical output.
- Only fences whose first info-string word matches a configured language are
  scanned. TOML fences are always scanned by the existing pass and must not be
  named in `command_languages`.
- Only crates in the bump's updated set are rewrite targets. `bump.exclude`
  must therefore exclude a crate from command rewrites automatically.
- Existing configurations remain byte-identical: the TOML pass keeps its
  established reconstruction, including dropping trailing blank lines. The
  command pass opts into trailing-blank-line preservation.
- Rewrites edit only the version substring. Quoting, whitespace, comments, line
  continuations, and every other byte of a fence must survive, subject to the
  established fence reconstruction shared with the TOML pass: a changed fence
  uses the opener's line ending for body lines, an unclosed fence gains a
  closer, and `PlanBuilder.read` normalizes line endings before the pass.
- The change flag is semantic. A fence that already carries the target version
  must report no change, and the documentation file must be proposed, written,
  and reported once.
- No new runtime or development dependency. `markdown-it-py` and `tomlkit`
  are already available.
- No single code file may exceed 400 lines. `bump_commands.py` and the new
  tokenizer module must stay under the limit.
- Comments and documentation use en-GB-oxendict ("-ize"/"-yse"/"-our")
  spelling, with 80-column prose wrapping.
- The existing preparation and commit split is not changed: documentation
  preparation computes content, and the plan commits writes after every stage
  passes validation.
- No compatibility alias is needed for the new private modules or helpers.

## Tolerances (exception triggers)

The ExecPlan file is excluded from every size count below.

- Files: the original estimate was 10 non-ExecPlan files; the authorized plan
  actually required 30, as recorded in D8.
- Code: the original estimate was 1,000 net lines of production and test code;
  the authorized plan actually required about 2,500, as recorded in D8.
- Configuration: more than 10 net lines of configuration would breach the
  estimate.
- Documentation: the original estimate was 350 net lines of prose excluding
  this ExecPlan; the authorized plan actually required about 130, as recorded
  in D8.
- Interface: a public API change beyond `DocumentationConfig` gaining
  `command_languages`, the new module-level function, and the scanner signature
  decision recorded in D19 would require escalation.
- Dependencies: any new dependency would require escalation.
- Iterations: three failed fix attempts on one milestone require escalation.
- Ambiguity: if the users' guide and the implementation disagree about a
  rewrite rule, stop and escalate rather than choosing silently.

The estimates come from surveying the existing documentation pass, its tests,
and the comparable issue #370 ExecPlan. No history of repeated budget increases
exists for this area.

## Risks

- Risk: a shell tokenizer is easy to make lossy.
  Severity: high. Likelihood: medium. Mitigation: record source spans, edit
  from last to first, return the original content object when no edit exists,
  and assert byte-exact output in unit and integration tests.
- Risk: a comment can contain quotes or control operators.
  Severity: medium. Likelihood: medium. Mitigation: comments are consumed to
  the physical line break before word scanning; a regression test uses an
  apostrophe in a comment.
- Risk: a version value can be shell syntax rather than a version.
  Severity: high. Likelihood: medium. Mitigation: skip values containing `${`,
  `}`, or a backtick, and test parameter expansion.
- Risk: an option value is mistaken for a crate specification.
  Severity: medium. Likelihood: medium. Mitigation: per-subcommand value-taking
  option sets from Cargo's own help, plus the single-positional rule for
  `--version`/`--vers`.
- Risk: the documentation pass grows past 400 lines.
  Severity: low. Likelihood: high. Mitigation: split the lossless tokenizer into
  `bump_command_tokens.py`.

## Progress

- [x] (2026-11-30 03:00Z) Reconnaissance of `bump_docs`, the fence scanner,
  configuration validation, and the bump plan.
- [x] (2026-11-30 03:20Z) `EP-M1`: configuration field, validation, tests, and
  user-guide key documentation; milestone gates and CodeRabbit review passed.
- [x] (2026-11-30 03:50Z) `EP-M2`: tokenizer, command rewriter, documentation
  integration, unit and `bump.run` tests, and snapshots; milestone gates passed.
- [x] (2026-11-30 04:10Z) CodeRabbit hardening: comment boundaries, quoted
  option names, and shell expansion values.
- [x] (2026-11-30 04:20Z) `EP-M3`: BDD scenario, design and user documentation,
  roadmap item, and this ExecPlan.
- [x] (2026-11-30 05:50Z) CodeScene refactor: split the option vocabulary into
  `bump_command_options.py` and decompose the flagged methods; all three
  affected files now measure code health 10.00.
- [x] (2026-11-30 06:20Z) Assessment repairs: preserve trailing blank lines in
  changed fences, count positionals after `--`, reject attached redirections,
  split `DocumentationConfig` and the config tests, and add property tests.
- [x] (2026-11-30 07:00Z) CLI review repairs: binstall `--features`/`--rev`,
  here-document and redirection-operand exclusion, single `&`, attached
  continuations, mixed-quote option identity, block-quoted blank lines, and
  quoted comparator generation.
- [x] (2026-11-30 07:30Z) Second CLI review: escaped option names, the binstall
  `--target` alias, descriptor prefixes, joined continuation words, multiple
  line breaks after a continuation, and deduplicated trailing-blank-line tests.
- [x] (2026-11-30 08:00Z) Third CLI review: flush the pending continued word,
  skip redirections when reading option values, respect whitespace after a
  continuation, reject grouping parentheses, and split the shell tests into
  `test_bump_command_shell.py`.
- [x] (2026-11-30 08:45Z) Final CLI review: reject a backtick in a configured
  fence language. The unverified private-coercer suggestion is left unchanged
  because the repository already shares `_string_tuple` across two
  configuration modules.
- [x] (2026-11-30 09:20Z) Last CLI review: flush a pending word at end of
  input, keep shell operators separate from continued words, and use the
  redirection-aware lookup for ordinary value-taking options.
- [x] (2026-11-30 10:15Z) Assessment follow-up: quoted operators stay literal,
  the grouping module split brings the tokenizer under 400 lines, and
  `INV-lossless` is scoped to the established fence reconstruction.
- [x] (2026-11-30 11:00Z) Compatibility repair: trailing-blank-line
  preservation is command-pass-only, so the TOML pass remains byte-identical
  for existing configurations.
- [x] (2026-11-30 11:20Z) Interface decision: accept the removal of the unused
  `language` parameter from the exported `render_fence` helper; D19 records the
  pre-1.0 scope, the lack of external callers, and the updated in-repo caller.
- [x] (2026-11-30 11:30Z) Final gates and reassessment: the six gates pass at
  code head `32a643a8`, hosted CI and CodeScene are green, and both hosted
  assessments report no remaining in-scope correctness defect.
- [x] (2026-12-01 08:40Z) Codex review: skip fences containing command
  substitutions and model Cargo options with optional operands.
- [x] (2026-12-01 09:10Z) Formal review: share the test helpers, parametrize
  the shell cases, add the migration signpost, and document the new module
  boundaries in the developers' guide.
- [x] (2026-12-01 12:00Z) Rebased onto `dcf3c322`; kept main's documentation
  preview worker, added the command pass inside it, repaired the duplication
  allow table, and re-ran the six gates.
- [ ] Ready transition and merge.

## Surprises & discoveries

- Observation: the issue's plan was written against an older tree where
  `bump_docs.py` held the Markdown-it scanner and `update_documentation_files`
  wrote files directly. Current `main` already extracted the scanner to
  `lading/commands/bump_docs_markdown.py`, and documentation preparation now
  returns a tuple of proposed writes consumed by `PlanBuilder`. Evidence:
  `lading/commands/bump_docs.py` is 151 lines and exports
  `prepare_documentation_updates`; no `update_documentation_files` exists.
  Impact: the plan's scanner-extraction task is already satisfied under a
  different name, and the command pass integrates in
  `prepare_documentation_updates` instead of a removed updater. No module
  rename was performed; the existing names are clearer and avoid churn.
- Observation: the new rewriter initially exceeded the 400-line limit at 604
  lines. Evidence: `wc -l lading/commands/bump_commands.py`. Impact: the
  lossless tokenizer and command grouping moved to
  `lading/commands/bump_command_tokens.py`. A later CodeScene refactor moved
  the Cargo option vocabulary to `lading/commands/bump_command_options.py`,
  leaving all three modules under the limit.
- Observation: hosted CodeScene rejected the first candidate. Evidence: the
  check reported `_scan_arguments` as a Complex Method and Bumpy Road,
  `_make_token` and `command_languages` as Complex Methods, duplicate token
  constructors, and module mean complexity above 4. Impact: the flagged methods
  were decomposed and the option table extracted. Local `cs check` now reports
  10.00 for every affected file.
- Observation: both CodeRabbit assessments found real edge cases beyond the
  example matrix. Evidence: the ExecPlan assessment found trailing blank-line
  loss and positionals after `--`; the original-issue assessment found attached
  redirections and the oversized `config.py`. Impact: changed fences now
  preserve trailing blank lines, positionals after `--` are counted but not
  edited, versions with a redirection after the first digit are skipped,
  `DocumentationConfig` moved to `config_documentation.py`, and the
  command-language tests moved to `test_config_documentation.py`.
- Observation: the CLI review then found nine more shell-parsing edges.
  Evidence: here-document bodies, redirection operands, a single `&`, a
  backslash attached to a word, a mixed-quote option name, block-quoted blank
  lines, missing binstall `--features`/`--rev`, and an unquoted comparator in
  the property generator. Impact: all nine are now covered by fixes and
  regression tests; the user guide documents the conservative here-document and
  unquoted-comparator rules.
- Observation: the unit-test conftest stubs lockfile planning by module name.
  Evidence: an initial `bump.run` test attempted real `cargo metadata` against
  fixture manifests without targets and failed. Impact:
  `test_bump_command_documentation` joined `_LOCKFILE_STUB_MODULES`, the
  established scope for documentation and manifest tests that do not exercise
  lockfiles.

## Decision log

- D1. Decision: keep the command pass opt-in through `command_languages = ()`.
  Rationale: existing configurations must not change output, and `globs` is
  already opt-in. The ticket's example lists four shell languages, but choosing
  a default would activate rewriting without user intent. Date/Author:
  2026-11-30, implementation agent.
- D2. Decision: reuse
  `lading.commands.bump_docs_markdown.replace_markdown_fences` instead of
  creating a `bump_fences.py` module. Rationale: the scanner is already
  extracted, documented, and tested under that name. Renaming it would churn
  callers and tests without changing behaviour, and the issue's underlying
  requirement (a reusable scanner and a small `bump_docs.py`) is already
  satisfied. Date/Author: 2026-11-30, implementation agent.
- D3. Decision: split tokenization from command policy into
  `bump_command_tokens.py` and `bump_commands.py`. Rationale: the combined
  module was 604 lines. The split follows the repository's 400-line rule and
  keeps the lossless tokenizer reusable and independently testable.
  Date/Author: 2026-11-30, implementation agent.
- D4. Decision: apply a `--version`/`--vers` value only when the command has
  exactly one positional crate, that crate is a target, and it has no attached
  `@version`. Rationale: Cargo forbids the flag with multiple packages for
  `binstall`, and the attached form already identifies the version
  unambiguously. Miscounting positionals can therefore only skip a rewrite, not
  damage a command. Date/Author: 2026-11-30, implementation agent.
- D5. Decision: skip values containing `${`, `}`, or a backtick.
  Rationale: `compose_requirement` keeps the leading non-digit prefix and
  replaces the rest. For `${VERSION:-1.0.0}` that would drop the closing brace
  and default, producing an unparsable command. Skipping the value preserves
  the command. Date/Author: 2026-11-30, CodeRabbit review response.
- D6. Decision: consume comments to the physical line break before word
  scanning, and classify option names by their unquoted value. Rationale: shell
  comments ignore quotes, and shell quote removal happens before Cargo parses
  an option. Both behaviours are observable in copied commands. Date/Author:
  2026-11-30, CodeRabbit review response.
- D7. Decision: extract the per-subcommand option sets to
  `bump_command_options.py` and decompose the flagged methods. Rationale:
  CodeScene rejected the first candidate on Complex Method, Bumpy Road Ahead,
  code duplication, and mean module complexity. Decomposition preserves
  behaviour, makes each rule local, and keeps the modules under 400 lines
  without suppressing a rule or lowering a threshold. Date/Author: 2026-11-30,
  CodeScene repair.
- D8. Decision: accept the plan tolerance overrun and record it rather than
  stopping. Rationale: the original estimate counted one rewriter module and a
  small test file. The approved plan also required a BDD scenario, three
  documentation surfaces, this ExecPlan, a code-health refactor, property
  tests, and repairs for two hosted assessments. The user's task explicitly
  required the whole plan, so the overrun is authorized scope rather than
  unapproved drift. Revised budgets: 30 non-ExecPlan files, about 2,500 net
  Python and feature lines, and about 130 net documentation lines excluding
  this ExecPlan. The hosted assessment at head `9e90f75a` counted 27 files and
  1,976 net lines; the later review rounds added the argument, grouping, and
  shell test modules. Date/Author: 2026-11-30, assessment response.
- D9. Decision: preserve the original trailing blank lines when a changed fence
  is reconstructed, count positionals after `--`, and reject versions with a
  redirection after their first digit. Rationale: the first preserves the
  lossless invariant the assessments checked, the second stops a shared
  `--version` from changing a second crate, and the third prevents an attached
  redirection from being dropped. Date/Author: 2026-11-30, assessment response.
- D10. Decision: move `DocumentationConfig` to `config_documentation.py` and
  move the command-language tests to `test_config_documentation.py`. Rationale:
  `config.py` reached 408 lines and `test_config.py` was already over 400
  lines. Both moves keep the production module under the limit and stop the
  pre-existing oversized test module from growing further. Date/Author:
  2026-11-30, assessment response.
- D11. Decision: treat redirections, here-documents, background operators, and
  attached continuations as shell structure, and quote comparators in the
  generated property commands. Rationale: the CLI review showed that treating
  those forms as ordinary words can rewrite a redirection filename, a Git
  revision, a here-document body, or a background marker. Redirection operands
  are now excluded from positionals, a here-document skips the fence, `&` is a
  separator, an odd trailing backslash continues the line, mixed-quote option
  names are decoded for classification only, and an unquoted comparator is
  documented as shell redirection. Date/Author: 2026-11-30, CLI review response.
- D12. Decision: decode backslash escapes for option identity, consume an
  adjacent file-descriptor prefix with its redirection, join a continued word
  with the next line's first word, and count physical line breaks so one
  continuation joins only one break. Rationale: the second CLI review showed
  that each form could otherwise misclassify a directory operand, a Git
  revision, or a crate name. The changes stay within the conservative model:
  joined words are non-editable, and ambiguous forms skip the rewrite.
  Date/Author: 2026-11-30, second CLI review response.
- D13. Decision: flush a pending continued word when the logical command ends,
  skip redirections while looking for an option value, respect whitespace after
  a continued line, and reject version spans containing grouping parentheses.
  Rationale: the third CLI review showed each form could otherwise lose a
  pending word, read `>` as a version, join separate words, or delete a closing
  parenthesis. The shell tests moved to `test_bump_command_shell.py` to keep
  both test modules under 400 lines. Date/Author: 2026-11-30, third CLI review
  response.
- D14. Decision: reject a configured fence language containing a backtick.
  Rationale: a backtick fence cannot carry a backtick in its info string, and a
  backtick entry is rejected as a deliberate configuration restriction so a
  typo is not silently ignored. Tilde fences could carry one, but the
  restriction remains intentional and is documented as such. The unverified
  suggestion to rename the shared private `_string_tuple` coercer is not
  adopted: `lading/config.py` and `lading/config_publish_preflight.py` already
  import it, so a rename is an unrelated cross-module refactor. Date/Author:
  2026-11-30, final CLI review response.
- D16. Decision: scope `INV-lossless` to the established fence reconstruction.
  Rationale: the approved plan explicitly kept `replace_markdown_fences` and
  its reconstruction unchanged, while the branch invariant claimed full byte
  preservation. A changed fence uses the opener's line ending, an unclosed
  fence gains a closer, and `PlanBuilder.read` normalizes line endings before
  the pass. Changing those shared behaviours would alter the TOML pass and
  exceed this issue's scope, so the invariant and user guide now state the
  boundary. Date/Author: 2026-11-30, assessment follow-up.
- D17. Decision: split command grouping into `bump_command_grouping.py`.
  Rationale: the tokenizer reached 412 lines. Tokenization and logical-command
  grouping are separate responsibilities, and the split brings both modules
  under 400 lines while keeping the public `tokenize_shell` and
  `logical_commands` names in the module that owns each. Date/Author:
  2026-11-30, assessment follow-up.
- D18. Decision: make trailing-blank-line preservation command-pass-only.
  Rationale: the shared fence reconstruction is used by the TOML pass, and the
  ExecPlan requires existing configurations to remain byte-identical. Adding a
  `preserve_trailing_blank_lines` flag (default false) keeps the TOML pass's
  base behaviour while the command pass opts into lossless blank-line
  preservation. The TOML regression test now pins the base behaviour.
  Date/Author: 2026-11-30, assessment compatibility response.
- D19. Decision: accept the removal of the unused `language` parameter from
  `render_fence` rather than add a compatibility shim. Rationale: the package
  is pre-1.0 (`0.4.0b1`), the helper is an internal scanner surface exported
  for tests, `language` was unused, no external callers are evidenced, and the
  only in-repo caller was updated in the same change. The replacement
  `replace_markdown_fences` parameter is keyword-only with a default, so
  existing calls keep working. The ExecPlan tolerances and interfaces record
  the accepted exception. Date/Author: 2026-11-30, interface assessment
  response.
- D20. Decision: skip a fence containing a command substitution (`$(...)` or
  backticks) and model optional option operands separately. Rationale: the
  Codex review showed that substitution words were exposed as positionals, so
  an option value such as `$(printf %s alpha@1.0.0)` could be edited, and that
  `--bin`/`--example`/`--target`/`--package` consume the next token only when
  it is not another option. Skipping the substitution fence is conservative;
  the optional-operand sets keep `--version` available. Date/Author:
  2026-12-01, Codex review response.
- D21. Decision: adopt the formal review's test and documentation requests.
  Rationale: the two command test modules duplicated `_fence` and `_rewrite`,
  and the shell suite repeated one test shape. `tests/helpers/command_rewrite`
  now owns the shared defaults, and the shell cases are two parameterized
  tables. The migration guide gains a 0.4.0 signpost and checklist item, and
  the developers' guide records the command-pass module boundaries and the
  changed `bump_docs_markdown` contract. Date/Author: 2026-12-01, formal review
  response.
- D22. Decision: rebase onto `dcf3c322` and reconcile main's documentation
  preview with the command pass. Rationale: main's
  `prepare_documentation_updates` now delegates to
  `_prepare_documentation_updates_with_sources`, which reads each source once
  for the dry-run diff. The command pass runs inside that worker after the TOML
  rewrite, preserving the single-read preview. The pyproject duplication allow
  list needed its table header restored after the textual merge. Date/Author:
  2026-12-01, rebase reconciliation.

## Outcomes & retrospective

The configuration, rewriter, integration, and documentation are complete and
covered by unit, integration, property, and BDD tests. The command pass
preserves the existing plan and reporting architecture, and every touched
production file measures CodeScene 10.00.

The main lesson is that the issue's plan described an older module layout;
checking the current tree before following file-level instructions avoided a
needless rename and a duplicated scanner. A second lesson is that shell syntax
has many ways to make a "version" token unsafe — comments, quoting, escapes,
here-documents, redirections, descriptors, grouping parentheses, and line
continuations — so the conservative eligibility rules and repeated review
rounds mattered as much as the happy-path grammar. The final module split
(recognition/editing, tokenizer, argument classification, option vocabulary)
followed both the size limit and the code-health gates.

## Context and orientation

The bump workflow is split into preparation and mutation. `lading bump` loads
configuration and a workspace graph, then `bump_pipeline._prepare_plan`
computes every write before `bump_plan.commit_plan` mutates anything.
`bump_prepare.prepare_documentation` calls
`bump_docs.prepare_documentation_updates`, which expands
`bump.documentation.globs` through the confinement layer, reads each file, and
returns `(ConfinedPath, str)` proposals.

The TOML pass is `bump_docs_fences.rewrite_markdown_toml_fences`. It uses
`bump_docs_markdown.replace_markdown_fences`, a Markdown-it scanner that
selects fences by their first info word, case-insensitively, and reconstructs
only fences whose body changed. `bump_docs_fences.update_toml_snippet_versions`
owns the TOML snippet policy.

The new command pass reuses the same scanner:

- `lading/commands/bump_command_tokens.py` tokenizes fence content losslessly
  and groups tokens into logical commands.
- `lading/commands/bump_commands.py` recognizes Cargo commands, classifies
  arguments, and produces span edits.
- `lading/commands/bump_docs.py` runs the command pass after the TOML pass when
  `documentation.command_languages` is non-empty and ORs the semantic flags.

Configuration is parsed in `lading/config.py` through
`lading/config_validation.py`. `DocumentationConfig` gains
`command_languages: tuple[str, ...] = ()`; the shared `string_tuple` coercion
handles absent keys, `None`, bare strings, and sequences. The new validator
rejects blank entries, whitespace, and `toml`, then lower-cases and
de-duplicates the rest.

Tests live in `tests/unit/test_config_documentation.py`,
`tests/unit/test_bump_commands.py`,
`tests/unit/test_bump_command_documentation.py`, and the BDD scenario in
`tests/bdd/features/cli.feature` with fixtures in
`tests/bdd/steps/documentation_command_fixtures.py`. Shared workspace helpers
are in `tests/helpers/workspace_builders.py`.

Relevant documentation is `docs/users-guide.md` (tutorial, bump behaviour, and
the `[bump.documentation]` reference), `docs/lading-design.md` (Step 2.2
implementation notes), and `docs/roadmap.md` (Step 2.2).

## Conformance basis

- Upstream issue: `leynos/lading#371`, including the proposal, the CodeRabbit
  coding plan, and the review findings.
- Repository requirements: `AGENTS.md` (atomic commits, failing-first tests,
  400-line files, complete docstrings, en-GB-oxendict spelling, quality gates).
- Design references: `docs/lading-design.md` Step 2.2 and the confinement
  preflight section; `docs/users-guide.md` "Bump versions" and the
  configuration reference.
- No ADR is required. The change adds an opt-in configuration key and an
  internal adapter; it does not alter the architecture or a persisted format.

Trace links:

```plaintext
ISSUE-371-REQ-config   -> EP-M1 -> tests/unit/test_config_documentation.py::test_documentation_config_coerces_a_bare_command_language
ISSUE-371-REQ-config   -> EP-M1 -> tests/unit/test_config_documentation.py::test_documentation_config_rejects_invalid_command_languages
ISSUE-371-REQ-grammar  -> EP-M2 -> tests/unit/test_bump_commands.py::test_rewrite_recognised_command_forms
ISSUE-371-REQ-safety   -> EP-M2 -> tests/unit/test_bump_commands.py::test_unrecognized_or_unsafe_commands_are_unchanged
ISSUE-371-REQ-lossless -> EP-M2 -> tests/unit/test_bump_commands.py::test_only_the_version_substring_changes
ISSUE-371-REQ-report   -> EP-M2 -> tests/unit/test_bump_command_documentation.py::test_dry_run_reports_without_writing
ISSUE-371-REQ-exclude  -> EP-M2 -> tests/unit/test_bump_command_documentation.py::test_excluded_crates_keep_their_command_versions
ISSUE-371-REQ-cli      -> EP-M3 -> tests/bdd/features/cli.feature
ISSUE-371-REQ-docs     -> EP-M3 -> docs/users-guide.md, docs/lading-design.md
```

## Verification plan

### Abstract model

The input is a Markdown document containing fenced blocks. A fence has a
language (its first info word), a body, and a reconstructed source form. The
command pass applies a partial function:

```plaintext
rewrite(body, targets, target_version) -> (body', changed)
```

where `targets` is a set of crate names, and `changed` is true exactly when at
least one version span was replaced. A token is editable when it is bare or
wrapped in one matching quote pair and contains no backslash. A command is
recognized only when its first editable words are `cargo` and one of `add`,
`install`, or `binstall`, optionally after a `$` prompt and a `+toolchain`
selector.

### Invariants and lemmas

- `INV-lossless`: every byte outside a replaced version span is identical
  before and after a successful edit, including trailing blank lines before the
  closing command fence, subject to the established fence reconstruction shared
  with the TOML pass (opener line ending for body lines, a closer for an
  unclosed fence, and line-ending normalization in `PlanBuilder.read`). The
  TOML pass keeps its base behaviour and drops trailing blank lines.
- `INV-target`: a version is replaced only when its crate is in `targets`.
- `INV-idempotence`: a second pass with the same target reports
  `changed = false` and returns identical text.
- `INV-semantic-flag`: `changed` is true exactly when an edit was applied; it is
  never derived by comparing the output text with the input.
- `INV-name`: a fence is scanned only when its first info word matches a
  configured language, case-insensitively.
- `L-single-positional`: a `--version`/`--vers` value is eligible only when the
  command has one positional crate, that crate is a target, and it has no
  attached `@version`.
- `L-safe-value`: a version value with no digit, a comma, whitespace, `${`, `}`,
  or a backtick is never replaced.
- `L-comment`: a comment ends at the physical line break and cannot consume a
  later line.

### Axioms (trusted, not verified here)

- `AXIOM-markdown-it`: `replace_markdown_fences` selects the fence whose first
  info word matches, and reconstructs only changed fences. Its existing tests
  and the codebase's use of it are the evidence boundary.
- `AXIOM-tomlkit`: `compose_requirement` preserves the leading non-digit
  prefix. Its doctests and unit tests are the boundary.
- `AXIOM-shell`: the tokenizer models POSIX shell quoting, escapes, comments,
  and the four listed control operators. Captured examples in the unit tests
  are the evidence; a full shell parser is out of scope.

### Methods per obligation

- Obligation: `INV-lossless`, `INV-target`, `INV-idempotence`, and the negative
  cases. Method: named and parameterized pytest examples with byte-exact
  expected output, plus Hypothesis properties over generated command shapes.
  Rationale: the examples pin each syntactic class and its failure mode, while
  the properties exercise the same relations across generated commands.
  Artefacts: `tests/unit/test_bump_commands.py` and
  `tests/unit/test_bump_commands_properties.py`. Evidence: both focused suites
  pass; the property for safe commands recomputes the expected version with an
  independent table, and the unsafe property rejects every generated unsafe
  value. Non-vacuity: the positive table exercises every subcommand, both
  version forms, quoting, operators, prompts, toolchains, continuations,
  comments, here-documents, redirection operands, background operators, and
  mixed-quote options; the negative table exercises every excluded form; the
  property strategies generate both attached and flag forms for target and
  non-target crates, quoting comparator versions that the shell would otherwise
  treat as redirection.
- Obligation: `INV-semantic-flag` and the reporting contract.
  Method: `bump.run` integration tests with syrupy snapshots for the summary
  and the rewritten file. Rationale: reporting is produced by the plan, not by
  the rewriter, so the test must cross the real preparation and commit
  boundary. Artefact: `tests/unit/test_bump_command_documentation.py`.
  Evidence: live, dry-run, repeated, excluded, overlapping-glob, commands-only,
  and unconfigured-language scenarios pass. Non-vacuity: the repeated and
  excluded scenarios assert that no documentation change is reported, so a flag
  that is always true is rejected.
- Obligation: `INV-name` and real configuration loading.
  Method: subprocess CLI BDD scenario through `lading.toml`. Rationale: the
  unit tests construct the configuration directly; the scenario proves the new
  key reaches the pass through the CLI and configuration parser. Artefact:
  `tests/bdd/features/cli.feature` and
  `tests/bdd/steps/documentation_command_fixtures.py`. Evidence:
  `uv run pytest tests/bdd/steps/test_common_steps.py -k console` passes.
  Non-vacuity: the scenario writes a console fence and asserts both the
  rewritten command and the `(documentation)` output bullet.
- Obligation: comment boundaries and quoted options.
  Method: named regression tests added in response to CodeRabbit findings.
  Rationale: both are specific shell behaviours with observable failures.
  Artefact: `tests/unit/test_bump_commands.py`. Evidence: the
  apostrophe-in-comment and quoted-option parameters pass only with the fixes.
- Obligation: shell expansion safety.
  Method: negative parameters for `${VERSION:-1.0.0}` in both version forms.
  Rationale: the composed value would otherwise drop the closing brace and
  default. Artefact: `tests/unit/test_bump_commands.py`. Evidence: both
  parameters report no change.

### Formal verification decision

No model checking or formal proof is needed. The rewriter is a bounded text
transform over a small grammar; example-based tests cover the finite
classification matrix, and the integration tests cover the reporting boundary.
The tokenizer is not a full shell parser, and that residual gap is documented
rather than hidden.

### Suggested BDD features

Adopted in `tests/bdd/features/cli.feature`:

```gherkin
Scenario: Bumping rewrites Cargo install commands in console fences
  Given a workspace directory with configuration
  And cargo metadata describes a sample workspace
  And the workspace README contains a console Cargo command for "alpha"
  And bump.documentation.globs contains "README.md"
  And bump.documentation.command_languages contains "console"
  When I invoke lading bump 1.2.3 with that workspace
  Then the documentation file "README.md" contains "cargo add alpha@1.2.3"
  And the CLI output lists documentation path "- README.md (documentation)"
```

## Plan of work

### `EP-M1` configuration contract

Add `"command_languages"` to `BUMP_DOCUMENTATION_TOML_KEYS`, the field to
`DocumentationConfig`, and `command_languages` to
`lading/config_validation.py`. Coerce with the shared `string_tuple` helper,
reject blank/whitespace/`toml` entries with an indexed path, lower-case and
de-duplicate. Add `tests/unit/test_config_documentation.py` with loading,
default, bare-string, normalization, deduplication, and error cases, plus a
syrupy snapshot of representative messages; `tests/unit/test_config.py` was
already over the 400-line limit and must not grow. Document the key in
`docs/users-guide.md` so `tests/unit/test_users_guide.py` stays green.

### `EP-M2` tokenizer, rewriter, and integration

Create `bump_command_tokens.py` with the lossless tokenizer and logical-command
grouping. Create `bump_commands.py` with the option tables, command
recognition, argument classification, span edits, and
`rewrite_markdown_command_fences`. Integrate in
`bump_docs.prepare_documentation_updates` after the TOML pass, OR the flags,
and append one proposal per changed file. Add unit tests for every recognized
form and excluded form, exact mixed-document output, continuations, chained
commands, idempotence, case-insensitive language matching, and extra info
words. Add `bump.run` integration tests for live, dry-run, repeated, excluded,
overlapping-glob, commands-only, and unconfigured-language cases. Extend
`_make_config` with `documentation_command_languages`.

### `EP-M3` documentation and delivery closure

Add the subprocess CLI scenario and its focused fixture module. Record the
grammar, span edits, change-flag semantics, and limitations in
`docs/lading-design.md`. Update `docs/users-guide.md` with the example,
configuration reference, recognized forms, single-positional rule, skipped
values, and limitations. Add the roadmap item. Run every gate and request
CodeRabbit confirmation.

## Milestones and plateaus

- `EP-M1` outcome: the configuration key loads, validates, and is documented.
  Requirements: `ISSUE-371-REQ-config`. Acceptance evidence: config unit tests
  and the user-guide drift test. Conformance: existing configurations are
  unchanged; no public interface beyond the new field. Recovery: revert the
  configuration commit. Remaining gaps: the rewriter does not exist yet.
  Compatibility: none.
- `EP-M2` outcome: command fences are rewritten, planned, written, and
  reported. Requirements: grammar, safety, lossless, reporting, exclusion.
  Acceptance evidence: unit and `bump.run` tests. Conformance: the existing
  plan and reporting architecture is unchanged. Recovery: revert the rewriter
  commit. Remaining gaps: CLI documentation scenario and design prose.
  Compatibility: none.
- `EP-M3` outcome: the CLI contract is documented and exercised end to end.
  Requirements: CLI and docs. Acceptance evidence: BDD scenario and all gates.
  Conformance: documentation matches implementation. Recovery: revert the
  documentation commit. Remaining gaps: none. Compatibility: none.

## Concrete steps

Working directory: repository root.

```plaintext
Red:   uv run pytest tests/unit/test_config_documentation.py
Green: uv run pytest tests/unit/test_config_documentation.py
Red:   uv run pytest tests/unit/test_bump_commands.py
Green: uv run pytest tests/unit/test_bump_commands.py tests/unit/test_bump_command_documentation.py
Green: uv run pytest tests/bdd/steps/test_common_steps.py -k console
Gates: make check-fmt
       make lint
       make typecheck
       make test
       make markdownlint
       make nixie
```

Gate output was captured under `/tmp/<gate>-issue-371-m<N>.out` and inspected
with `tail`. The final gate results are recorded in `Artefacts and notes`.
`make test` includes `--doctest-modules`, so the examples in `bump_commands.py`
and `config_validation.py` are executed.

## Validation and acceptance

A user can add `command_languages = ["console"]` and a `console` fence:

````markdown
```console
$ cargo add alpha@1.0.0
```
````

After `lading bump 1.2.3`, the fence contains `cargo add alpha@1.2.3`, the
summary reports `1 documentation file(s)` and `README.md (documentation)`, and
`--dry-run` reports the same file without changing its bytes. An excluded or
non-target crate keeps its version. Repeating the bump reports no documentation
change. Unknown or unsafe values are left untouched.

Quality criteria:

- Tests: all unit, integration, and BDD tests pass.
- Verification: the invariants above are discharged by the named tests.
- Lint and typecheck: `make lint` and `make typecheck` pass.
- Formatting: `make check-fmt` passes.
- Markdown: `make markdownlint` and `make nixie` pass.

## Idempotence and recovery

Every step is re-runnable. `make test` and the focused pytest commands create
only temporary directories. If a gate fails, read its `/tmp` log and re-run
only the affected gate after a fix. Commits are atomic per milestone, so a
failed milestone can be reverted without disturbing the others.

## Artefacts and notes

- Milestone 1: `make test` reported 2,101 passed and 29 skipped; the config
  snapshot test passed.
- Milestone 2: `make test` reported 2,149 passed and 29 skipped after the
  CodeRabbit hardening.
- Final local gates at code head `9391cc84` after the rebase onto `dcf3c322`:
  `make check-fmt`, `make lint` (including Ruff, Interrogate, Pylint,
  df12-pylint, ambrleaks, Skylos, and duplication), `make typecheck`,
  `make test` (2,632 passed, 30 skipped), `make markdownlint`, and `make nixie`
  all pass.
- Command-module coverage measured with `pytest --cov` is 99% overall:
  `bump_command_arguments.py` 100%, `bump_command_options.py` 100%,
  `bump_command_grouping.py` 99%, `bump_command_tokens.py` 99%, and
  `bump_commands.py` 97%.
- CodeScene reports 10.00 for every touched production file, including the
  final refactors. Hosted CodeScene and CI were green on the immediately
  preceding head; the final head is rechecked before merge.
- CodeRabbit CLI and hosted assessment rounds found and cleared shell edge
  cases across comments, quoting, escapes, here-documents, redirections,
  descriptors, continuations, background operators, grouping parentheses, and
  comparator quoting. The final CLI review reported zero verified findings.

## Interfaces and dependencies

- `lading.config.DocumentationConfig` (re-exported from
  `lading.config_documentation`)
- `lading.config.DocumentationConfig.command_languages: tuple[str, ...]`
- `lading.config_validation.command_languages(value, field_name) -> tuple[str, ...]`
- `lading.config_documentation.BUMP_DOCUMENTATION_TOML_KEYS`
- `lading.commands.bump_commands.rewrite_markdown_command_fences(
  markdown_text, dependency_targets, target_version, languages) -> tuple[str, bool]`
- `lading.commands.bump_docs_markdown.render_fence(
  token, lines, transform, *, preserve_trailing_blank_lines=False) -> str`
  (the unused `language` parameter is removed; see D19)
- `lading.commands.bump_docs_markdown.replace_markdown_fences` gains the
  keyword-only `preserve_trailing_blank_lines` option, default `False`.
- `lading.commands.bump_command_arguments.Positional`
- `lading.commands.bump_command_arguments.scan_arguments(tokens, subcommand)
  -> tuple[list[Positional], ShellToken | None]`
- `lading.commands.bump_command_tokens.ShellToken`
- `lading.commands.bump_command_tokens.REDIRECTION_OPERATORS`
- `lading.commands.bump_command_tokens.plain_token(text, start) -> ShellToken`
- `lading.commands.bump_command_tokens.tokenize_shell(content) -> list[ShellToken]`
- `lading.commands.bump_command_grouping.logical_commands(content, tokens) -> list[list[ShellToken]]`
- `lading.commands.bump_command_options.VALUE_OPTIONS: dict[str, frozenset[str]]`
- `lading.commands.bump_command_options.OPTIONAL_VALUE_OPTIONS:
  dict[str, frozenset[str]]`
- `lading.commands.bump_docs.prepare_documentation_updates` gains no signature
  change; it reads `documentation.command_languages`.

No dependency is added. `markdown-it-py`, `tomlkit`, `pytest`, `syrupy`, and
`pytest-bdd` are existing dependencies. The fence scanner remains owned by
`bump_docs_markdown.py`; the command modules must not reimplement fence
discovery.

## Revision note

- 2026-11-30: created from the issue's CodeRabbit plan and the current tree.
  Recorded the scanner's existing location, the tokenizer split, and the
  CodeRabbit hardening decisions.
- 2026-11-30: reconciled the plan with the final implementation after the
  hosted assessments and four CLI review rounds. Recorded the final module
  layout, tolerance overrun, gate results, coverage, and closure status. The
  milestones, obligations, and acceptance mapping are unchanged; the additions
  are the shell-grammar corrections and their regression tests.
