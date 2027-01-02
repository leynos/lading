# Lading developer guide

This guide documents internal APIs, testing patterns, and development workflows
for contributors to `lading`. For the end-user CLI reference and `lading.toml`
configuration, see the [user guide](./users-guide.md). For repository operating
rules and required quality gates, see the [agent instructions](../AGENTS.md).

## Coverage ownership

Main is the sole owner of CodeScene publication. `coverage-main.yml` runs on
pushes to main, and it is the only place in this repository that holds
`CS_ACCESS_TOKEN`, names a CodeScene endpoint or invokes `cs-coverage`. Its
upload step also guards on `refs/heads/main`, stating at the step what the
trigger implies, so a trigger added later cannot reach an upload from a branch
CodeScene does not analyse. Runs queue per ref rather than cancelling one
another, because two pushes in quick succession would otherwise contend for the
upload and for the ratchet baseline cache, and a cancelled run leaves main's
coverage unpublished. Pull-request CI runs the suite and measures coverage for
its own ratchet only: it uploads no coverage artefact, does not check coverage
against CodeScene, and no longer fetches full Git history, which existed only
so the removed gate could reach a merge base.

The token itself never enters an `env` on the publisher. A
`Check CodeScene token availability` step (id `codescene_token`) runs exactly
`echo "available=${{ secrets.CS_ACCESS_TOKEN != '' }}" >> "$GITHUB_OUTPUT"`,
with no `if:` and no `env`. GitHub evaluates the expression before the shell
starts, so the command writes a literal `true` or `false` and the token enters
no process. The upload's condition reads
`steps.codescene_token.outputs.available == 'true'` beside its push and ref
guards, and the upload takes `access-token: ${{ secrets.CS_ACCESS_TOKEN }}`
directly. The upload is a composite action, and a composite action's nested
steps inherit the calling step's environment, so a token bound in the step's
`env` reached every one of them. The shared CV-005 checker
(`make test-workflow-contracts`) holds the shape (`token.scope`). Its positive
half requires the token to be named exactly in the check's command and the
upload's input, because deleting the token would otherwise pass for keeping it
out of an `env` while the upload skipped forever. A merge made by the
Dependabot automerge workflow's `GITHUB_TOKEN` fires no push event, so such a
merge publishes no coverage until the next push to main; that is a known
exception (see
[shared-actions issue 518](https://github.com/leynos/shared-actions/issues/518)).

That is one half of the estate rule. The other half puts the shared
`generate-coverage` action on both lanes with its coverage ratchet, and this
repository now does that too; see [coverage generation](#coverage-generation)
for how. The adoption was blocked for a while on two things that reached
shared-actions together: `python-source`, which keeps the metric on `./lading`
rather than broadening it to tests and fixtures, and a fix making the isolated
coverage environment reach child processes. Without the second, the cmd-mox
tests in `tests/unit/test_upload_release_wheels.py` could not find the
executables they create; an earlier repin was tried, reddened exactly those
three tests, and was reverted.

The uploader is pinned past shared-actions `f68e8e2e`, which resolves the
`cs-coverage` version from a committed manifest rather than fetching the latest
release; an unpinned CLI is what broke Cobertura parsing across the estate, and
this step is the only place left to fix it. No checksum input is passed.
`installer-checksum` is rejected when it carries a value, and its replacement
`archive-checksum` only restates the manifest archive digest the action already
checks. The optional inputs are omitted, so the manifest's own pin stands.

## Markdown linting

CI lints Markdown only through `DavidAnson/markdownlint-cli2-action`, pinned to
the commit `v24.2.0` points at rather than to the annotated tag object of the
same name. The tag object's SHA is immutable but is not a commit, so a pin
naming it names a different kind of object than a commit pin does. No CI step
invokes `markdownlint-cli2` from a `run:` line: that would resolve whatever
version the runner happened to carry, which is the drift the pin exists to
stop. Locally, `make fmt` calls `scripts/format_markdown.py` and
`markdownlint-cli2 --fix`, and `.markdownlint-cli2.jsonc` is the canonical
configuration, so the rules the action applies are the rules a contributor
sees. The two vendored cuprum guides carry a narrow `overrides` entry that
disables MD013 and MD034 for them alone; their lines are upstream's, and
repairing them would break the "imported unchanged" contract described under
[Reference documents](contents.md).

`make fmt` and `make check-fmt` run `scripts/format_markdown.py`, which asks
`mdtablefix` for its own `--git --include-untracked --list-files` selection and
removes the two vendored `docs/cuprum-*.md` guides before formatting what
remains. The selection is deliberately the formatter's rather than a copy of it
in the Makefile: `mdtablefix` folds `md`, `mdc`, and `markdown` to lower case,
skips an index entry whose file has gone, refuses symbolic links and paths
outside the tree, deduplicates hard links by canonical name, and reports a
failed Git query as a failure. An earlier Makefile spelling rebuilt that
selection with `git ls-files` and a case-sensitive pathspec, piped through
`xargs -r`, which lost all three of the last behaviours: a failed `git` exited
zero, an uppercase `.MD` file was never selected, and a tracked-but-deleted
file reached the formatter positionally. The wrapper has no exclude option to
offer either, so it takes the vendored names out of the list the formatter
reported and passes the rest as explicit files.

Listing files reads none of them, so the guard `mdtablefix --in-place` applies
against a file carrying conflict markers during a paused merge, rebase, revert,
or cherry-pick is never reached on that path. The wrapper applies that one rule
itself, and only where the formatter would: it probes the file with the
formatter's own `--check` and refuses only a file that would actually be
rewritten, printing the same refusal sentence. `--allow-conflicted` is consumed
rather than forwarded, because `mdtablefix` defines it only for a selection it
made itself, and it means the same thing here: skip the guard.

The formatter runs with `--wrap --renumber --breaks --ellipsis --fences`. It
needs mdtablefix 0.6.1 or later, the first release whose `--git` selection has
the behaviours above. CI installs 0.6.1 through the shared `install-mdtablefix`
action, with the pin in `.github/workflows/ci.yml`. 0.6.1 also fixes the 0.6.0
bugs that changed Markdown content: `--wrap` breaking text with no whitespace,
Setext headings turned into rules, and `--renumber` changing a list's start.
Install the same version locally with `cargo binstall mdtablefix@0.6.1`.

Both stages are gated in CI, in different modes. `make check-fmt` re-runs
`mdtablefix` in `--check` mode and fails on any drift, and the pinned
Markdownlint action lints without rewriting. `markdownlint-cli2 --fix` runs
only in `make fmt`: a gate must never edit the tree it is checking, so CI never
carries the autofix.

That difference matters for one shape in particular. `mdtablefix --wrap`
measures a physical line, so a bare reference such as `(issue #252)` can be
broken so that `#252)` begins the next line. Markdownlint then reads that line
as an ATX heading with a missing space, reports `MD018`, and its autofix
inserts the space to make `# 252)`. The paragraph has become a heading, with
`MD022` and `MD026` following, and its meaning has changed for every renderer.
mdtablefix 0.6.1 has no option that keeps a line break from landing before a
hash, so the remedy is the prose, not the configuration.

Write issue and pull-request references in prose as links, for example
`[#252](https://github.com/leynos/lading/issues/252)`. A linked reference
begins with `[`, which neither formatter stage can turn into a heading, and it
survives both unchanged. The same rule keeps a bare `#NNN` out of a wrapped
paragraph: do not fall back on a literal U+00A0, because some tools treat it as
ordinary whitespace and it is invisible in the source.

`tests/unit/test_markdown_heading_files.py` and
`tests/unit/test_markdown_heading_shapes.py` enforce the shape, over the
helpers in `tests/helpers/markdown_headings_files.py` and
`tests/helpers/markdown_numeric_headings.py`. The scan covers every Markdown
file the linter reads and fails on a digit-led ATX heading that either follows
prose or does not match the repository's numbered-section forms. Fenced code is
skipped, HTML comments count as raw HTML, and block-quote and list containers
are read the way the linter reads them, so a quoted heading and a heading
inside a list item are judged by their own container's context. Run the tests,
with the rest of the suite, through `make test`.

The wrapper is a PEP 723 script under `scripts/`, so it is gated like the rest
of that tree: Ruff, Interrogate, Pylint, and `ty` all read it, and its
`scripts/format_markdown.py.lock` is committed and checked for freshness the
same way the uploader's is. `make check-fmt` runs it through
`uv run --locked --script`, so a stale lock fails the gate rather than being
re-resolved on the fly.

`tests/workflow_contracts/test_coverage_ownership.py` holds the shapes the
shared CV-005 checker does not, and enumerates the workflow directory rather
than naming files, in both the `.yml` and `.yaml` spellings, so a lane added
later is covered the day it appears. It keeps: the pull-request lane's refusal
to fetch full history, the uploader's full-SHA pin, the retired-input and
retired-revision checks, `setup-uv` pinned to one commit across the lanes, the
ban on a hand-rolled slipcover invocation, each shared coverage input in turn,
and the Markdown lint pin. Each was proved by putting the forbidden thing back,
and fails one case and no other. The checker (`make test-workflow-contracts`)
holds the rest: the CodeScene contact and the single uploader, the upload mode
and guard, the publisher's concurrency block, the baseline writer, the lane's
report archive, the token's scope, the `codescene` environment and the
interpreter.

`tests/workflow_contracts/test_markdown_format_gate.py` holds the formatting
gate itself: that `lint-test` runs `make check-fmt`; that the rendered recipe
(read through `make -n check-fmt`) still passes the five formatting rules in
`--check` mode and never `--in-place`; and that the wrapper, run against the
real formatter in a scratch repository, still asks mdtablefix for its
`--git --include-untracked` selection, so an untracked file reaches the check.
Without those assertions the step could survive while the target quietly
stopped checking.

## Spelling policy

Run `make spelling` to enforce en-GB-oxendict prose spelling. The gate
regenerates `typos.toml` from the live shared dictionary and the
`typos.local.toml` overlay on every run, so `typos.toml` is never drift checked
in CI. Put narrow repository-specific exceptions in `typos.local.toml`; never
edit generated entries by hand.

`TYPOS_CONFIG_BUILDER_VERSION` in the `Makefile` pins the
`typos-config-builder` release the gate runs (currently `v0.1.3`). Raise it
together with the regenerated `typos.toml`, never on its own.

The builder requires Python 3.14, so the `Makefile` runs it with
`uv tool run --python 3.14`. `uv` downloads that interpreter when it is
missing; environments that forbid downloads must provide Python 3.14.

## Development invocation

The console script resolves to `lading.cli.main`. During development, the
implementation module may be invoked directly:

```bash
uv run python -m lading.cli --help
```

## CLI result and diagnostic boundary

`lading.cli.app` is constructed with `result_action="return_value"`. Cyclopts 4
otherwise defaults to `print_non_int_sys_exit`, which renders a command's
return value through Rich and calls `sys.exit`; that would both break in-process
`app(...)` calls and re-wrap summaries that callers parse.

The rule for new code is:

- **A command returns its result; it does not print it.** `_dispatch_and_print`
  prints a non-`None` result once, with `print`, and maps an `int` to the exit
  status. `main()` owns bootstrap, configuration, and workspace errors.
- **Diagnostics go to stderr; help and summaries go to stdout.** Cyclopts's
  error console is stderr, so parse and validation errors are asserted there.
  Never merge the two streams in a test: assert the diagnostic on stderr and
  assert it is absent from stdout.
- **Normalize Rich output before asserting on it.** Use
  `tests/helpers/cli_diagnostics.normalize_diagnostic`, which strips ANSI
  escapes and box drawing and collapses whitespace. Assert exact text only for
  messages `lading` owns; match Cyclopts's own diagnostics on a distinctive
  fragment.
- **Pin the contract, not the library default.**
  `tests/unit/test_cyclopts_contract.py` describes the upstream behaviour with
  a throwaway app, and `tests/unit/test_cli_dispatch.py` pins the dispatcher's
  outcome matrix. A Cyclopts upgrade that changes either fails a small,
  self-describing test.

The full policy, the exit-code table, and the dependency floor are in
[ADR-011](adrs/adr-0011-cyclopts-4-cli-result-and-diagnostic-boundary.md).

## Build environment

The Makefile resolves the `uv` executable through the `UV` variable:

```make
UV ?= $(shell command -v uv 2>/dev/null || printf '%s/.local/bin/uv' "$$HOME")
```

When `uv` is available on `PATH`, `command -v uv` supplies the executable path.
If it is not on `PATH`, the Makefile falls back to `$HOME/.local/bin/uv`, which
matches the default user-local installation path used by the project
environment. Targets that create the virtual environment, sync dependencies,
run builds, or execute tests should depend on and invoke `$(UV)` rather than a
literal `uv` command, so Makefile validation and command execution use the same
resolved executable.

## Linting workflow

Run the Python lint gate with:

```bash
make lint
```

The target is deliberately seven-stage. Ruff runs first because it is fast,
handles broad style and correctness checks, and imports the stricter lint
policy used by `leynos/episodic`. If Ruff passes, the target runs the
`lint-docstrings` target to enforce **100% docstring coverage**: one
`interrogate` run with `--fail-under 100` across `DOCSTRING_TARGETS` (`lading`,
`tests`, `scripts`, `docs` and `benchmarks`). The command line carries no
nested-definition exemption. The target prints every scanned definition (`-vv`)
and also fails on any `MISSED` row, because Interrogate rounds its percentage
to one decimal and the threshold alone can pass a lone gap. If it passes, the
third stage runs the pinned Pylint release under managed CPython at the project
baseline through `uv tool run`. That stage is focused on rule families that
complement Ruff, especially logging format safety, pattern matching checks,
selected simplification checks, deprecated standard-library usage, file
hygiene, and design-size limits. The fourth stage runs a selected allow-list of
`df12-python-lints` checks under CPython at the baseline, evaluating
version-gated diagnostics against that same baseline. The fifth stage runs
`ambrleaks`, which scans Syrupy snapshots under `tests` for values that should
have been redacted. The sixth stage is Skylos, a blocking, strict,
production-only dead-code scan across `lading`. The seventh and final stage is
the code-duplication gate, after which the lint gate is complete.
[ADR-003](adrs/adr-0003-three-tier-python-linting.md) records the policy
decision, including the
[2026-09-07 addendum](adrs/adr-0003-three-tier-python-linting.md#addendum-docstring-coverage-for-tests-and-scripts-2026-09-07)
extending Interrogate coverage to `tests` and `scripts`, and the
[2026-11-07 addendum](adrs/adr-0003-three-tier-python-linting.md#addendum-no-nested-definition-exemptions-2026-11-07)
that removed the nested-definition exemptions.

## Code-duplication gate

The final stage of `make lint` is a blocking code-duplication gate, which can
also be run on its own:

```bash
make duplication
```

It runs the pinned [nose](https://github.com/corca-ai/nose) detector over the
maintained first-party roots (`lading` and `scripts`) and reports duplication
families ranked by refactoring value. Every family must then be either
extracted or recorded as a reasoned exception. The objective is to remove
unjustified repeated logic and to keep intentional parallels explicitly
reviewable, **not** to drive the duplication count down through indiscriminate
abstraction or suppression.
[ADR-010](adrs/adr-0010-adopt-nose-duplication-gate.md) records the decision,
the scan scope, and the adjudication of this repository's initial findings.

The gate is the installed `df12-duplication` command from
[df12-python-lints](https://github.com/leynos/df12-python-lints), pinned by
commit in the Makefile (`DF12_GATES_SHA`). `make duplication` runs
`df12-duplication install` first, which downloads the `nose` release named by
`[tool.nose] version` into `.tools/nose` and verifies it against the digest
table shipped in the package; it is a no-op when the binary is already present
and correct. Source compilation never happens, so a missing release artefact
fails provisioning. `NOSE_BIN` overrides the binary location; a relative value
resolves against the repository root. The command's behaviour, tests and
benchmarks live in df12-python-lints, and CI runs it through `make lint`.
Bumping the package means editing `DF12_GATES_SHA`.

The detector version lives only in `[tool.nose].version` in `pyproject.toml`.

### Recording an exception

When a reported family is intentional parallel structure, record why:

```bash
make duplication-allow \
  FIRST='lading/commands/example.py' \
  SECOND='lading/commands/other.py' \
  REASON='Why these two must remain separate.'
```

For a family with several additional members, pass them as one
whitespace-separated `SECOND` value (each member becomes its own `--second`):

```bash
make duplication-allow \
  FIRST='lading/commands/example.py' \
  SECOND='lading/commands/other.py lading/commands/third.py' \
  REASON='Why these contracts must remain separate.'
```

`FIRST` and `REASON` are required. Values are accepted only when supplied on the
`make` command line, so exported environment values cannot record an exception
nobody asked for. They are passed through the environment, so a reason
containing spaces, quotes, dollar signs, or command-substitution-looking text
is stored exactly as written rather than being re-expanded as Make or shell
program text. Recursive globs must start at a named repository directory: never
record an unanchored pattern such as `**/*.py`, because it could silence every
reported source file. The `df12-duplication` command refuses any key that
starts with a wildcard.

An entry silences a family only when **every** location it reports is covered
by one of the entry's keys, so adding a copy in an unlisted file blocks the
gate again. A `unit = "path[::name]"` entry supplies a single key;
`members = [...]` supplies two or more. Keys are repository-relative paths,
optionally suffixed with `::name` to require the detector's unit name; they are
never line numbers or detector IDs, both of which churn. A non-blank reason is
mandatory.

Edits go through an atomic read-modify-write under a sidecar lock, so comments
and unrelated configuration survive and repeating the same command is
idempotent. The lock coordinates writers following that protocol; it does not
coordinate unrelated editors that do not.

### Reading the report

Exclusions and the ranking budget have consequences worth knowing before
concluding that a clean run means the codebase is duplication-free:

- `exclude` globs are anchored to each scan **root**, not to the repository
  root, so a repository-relative glob such as `scripts/tests/**` matches
  nothing and excludes no files. Write them `**/`-prefixed.
- `top = 0` asks for every family, so the adjudicated surface is the whole
  scan and nothing is measured but not enforced. concordat's
  `python-duplication-gate` rule (NS-001) requires it.
- Stale-entry reporting means "unmatched in this scan", not "proven gone".
  Confirm a removal by inspecting the source before deleting an entry.

The gate fails **closed**. A missing or wrong-version binary, a timeout, a
failed command, malformed JSON, or an invalid report shape raises with a
diagnostic rather than being treated as an empty findings list, so a gate that
could not run never reports success.

The relevant Makefile variables are:

- `RUFF_VERSION` — the Ruff version, read from the `ruff==` dev dependency in
  `pyproject.toml`, which Dependabot moves. It is written nowhere else. An
  environment value overrides it, and `fmt`, `check-fmt` and `lint` fail if the
  pin is missing.
- `RUFF` — the pinned Ruff command
  (`uv tool run --from ruff==$(RUFF_VERSION) ruff`) that the `fmt`,
  `check-fmt`, and `lint` targets invoke.
- `TY_VERSION` — pinned ty version used by `make typecheck`; defaults to
  `0.0.56`. ty is pre-1.0 and diagnostics shift between releases, so bump it
  deliberately and fix any new diagnostics in the same commit. CI does not
  install ty separately; it runs whatever `TY_VERSION` pins.
- `TY` — the pinned ty command (`uv tool run --from ty==$(TY_VERSION) ty`)
  that the `typecheck` target invokes.
- `PYTHON_BASELINE` — the single Python baseline every gateway derives from;
  defaults to `3.14`. Ruff's `target-version`, Pylint's `py-version`, the
  managed interpreters behind `uv tool run`, and `ty --python-version` all read
  this value, so a baseline bump is one edit in the Makefile plus the mirrors
  the workflow-contract tests pin.
- `PYLINT_PYTHON` — Python executable used by `uv tool run`; defaults to
  `$(PYTHON_BASELINE)`. The interpreter is pinned to the baseline release
  rather than the bare `3` alias, so a new minor release cannot silently change
  the parsed grammar.
- `PYLINT_VERSION` — pinned Pylint release; defaults to `4.0.9`.
- `PYTHON_SOURCE_ROOTS` — the trees walked for Python source; the roots that
  exist are discovered with `$(wildcard …)` so a missing optional root cannot
  truncate the list or turn into a build error.
- `PYTHON_SOURCES` — the file list every row of the gateway runs over. It is
  built from two predicates, not one: a `*.py` suffix test, plus a match on an
  executable's `uv run python` shebang. The second exists because
  `scripts/publish-check/bin/cargo` is a Python program with no extension --
  `cargo` is the name it must carry to shadow the real binary on `PATH`, so
  renaming it is not an option, and a suffix-only sweep would leave it ungated
  while the lint still reported green. Two
  `tests/workflow_contracts/test_lint_environment.py` cases hold the rule: one
  asserts the shebang predicate is present, the other expands `make -n lint` and
  `make -n typecheck` and asserts the extensionless file is on both command
  lines, so a file that is discovered but never passed to a tool fails too. The
  two predicates are matched by one batched `find` walk, which is fail-closed:
  `$(.SHELLSTATUS)` is read on the line after the `$(shell ...)`, and a
  non-zero status aborts the build rather than trimming the list. The shebang
  reader is batched with `-exec ... {} +` rather than `\;` because a per-file
  child's exit status is discarded by `find`, which would hide an unreadable
  file behind the same zero a non-match produces.
  `tests/workflow_contracts/test_python_source_discovery.py` covers the
  behaviour: it runs the discovery command over a controlled fixture tree and
  asserts exact inclusion and exclusion, and it proves the guard stops the
  build before any gate command is rendered when the reader fails.
- `PYLINT_TARGETS` — files passed to Pylint; defaults to `PYTHON_SOURCES`. It
  is a file list rather than a directory list on purpose: Pylint treats a
  directory containing an `__init__.py` as a package and does not recurse into
  it, so `tests/` stops at `tests/` and every module beneath it goes unlinted
  while the gate still passes.
- `PYLINT` — full
  `uv tool run --managed-python --python $(PYLINT_PYTHON)` with
  `--from 'pylint==$(PYLINT_VERSION)' pylint` invocation.
- `DF12_PYTHON_LINTS_REF` — pinned `df12-python-lints` revision used by the
  df12 Pylint and `ambrleaks` stages; defaults to
  `4cf41736cce2f7ba2778882a5c629c044568a0e5` (tag `v0.3.0`) and must remain
  aligned with the development dependency in `pyproject.toml`.
- `DF12_PYTHON` — CPython interpreter used by the df12 Pylint and `ambrleaks`
  stages; defaults to `$(PYTHON_BASELINE)`.
- `DF12_PYLINT_MESSAGES` — explicit allow-list of enabled df12 Pylint message
  IDs, including `C9112` (`redundant-future-annotations`). There is no
  `--ignore-paths` exemption anywhere in the Makefile: the rule runs over every
  gated file. The pytest-bdd step modules look like they need one and do not --
  they import the names they annotate with, because collection resolves a
  step's annotations through the defining module's globals.
- `DF12_PYLINT` — isolated Pylint invocation that loads the df12 plug-in under
  managed CPython at the baseline and evaluates version-gated checks against
  that same baseline without replacing the project's `.venv` interpreter.
- `AMBRLEAKS` — isolated `df12-python-lints` tool invocation used to scan
  Syrupy snapshots under `tests`.
- `DF12_GATES_SHA` — the df12-python-lints commit that provides the Skylos and
  duplication gates, separate from the v0.3.0 tag that provisions Pylint and
  `ambrleaks`.
- `SKYLOS` — the installed `df12-skylos` command, run under
  `$(PYTHON_BASELINE)`. The package's `skylos` extra carries the one Skylos
  pin. Skylos parses source using its own runtime AST, so the interpreter
  prevents phantom findings when newer Python syntax is present. The production
  roots live in `[tool.df12_skylos]` and the exclusions in `[tool.skylos]`,
  which keeps test modules out of the blocking dead-code gate.
- `DUPLICATION` — the installed `df12-duplication` command.

The `lint` target depends on `build`, `uv`, and `interrogate`, so it creates
and syncs the virtual environment before checking virtual-environment tools.
Ruff and Skylos are provisioned in the recipe commands, not as Makefile
prerequisites. Keep any future lint additions wired through Makefile
prerequisites and command invocations, so local failures remain early and clear.

The workflow-contract tests parse the Makefile with Makeutil. CI installs it
with the shared `install-makeutil` action, which downloads a prebuilt release
and checks it against a pinned digest and the release's own `.sha256` file.
Locally, download `makeutil-x86_64-unknown-linux-musl` (or the `aarch64` build)
from the release the `install-makeutil` action defaults to, listed at
<https://github.com/leynos/makeutil/releases>, verify it against the matching
`.sha256` file, and put it on `PATH` as `makeutil`.

Ruff, Pylint, and Skylos policy live in `pyproject.toml`. The Ruff
configuration enables preview rules, targets Python 3.14, imports the selected
`episodic` rule set, and bans deprecated `typing` aliases in favour of built-in
collection types, `collections.abc`, `collections`, `contextlib`, or `re` as
appropriate. The Pylint configuration keeps both passes opt-in. The built-in
pass uses the chosen checks, while the df12 pass disables built-in messages and
enables a fixed allow-list of `df12-python-lints` diagnostics under managed
CPython at the baseline. Local ignores and thresholds document existing
codebase constraints that should be addressed as focused cleanup work rather
than incidental lint-gate churn.

Skylos runs with concise, non-interactive output, dead-code analysis only, no
uploads or provenance collection, and no repository-wide grep verification. The
latter two constraints keep the local and CI gate deterministic and prevent
test references from distorting production liveness. It never modifies source
files.

Treat every Skylos finding as dead code until its caller is verified. Remove
genuine dead code. When a protocol-dispatched method, framework callback, or
other runtime boundary cannot be inferred statically, add a precise, typed
entry-point rule under `[tool.skylos.dead_code]`, using the fully qualified
symbol and a reason that identifies the verified caller. Use `type = "method"`
for methods. The configured entry points are the version-controlled Skylos
allow-list; do not add unexplained broad exceptions.

Use `make skylos-allow SYMBOL=... REASON=...` only when no typed entry-point
rule can model the boundary. Both values must contain non-whitespace content;
`df12-skylos allow` rejects missing or whitespace-only values. `NAME` must not
be used: WSL injects it with the hostname. The command serializes documented
whitelist writes under the ignored `.pyproject.toml.df12.lock`. Never use a
broad or unreasoned exception, and remove allow-list entries when the runtime
boundary disappears.

## Testing hooks

Behavioural tests invoke the CLI as an external process and spy on the `python`
executable with [`cmd-mox`](./cmd-mox-usage-guide.md). Setting
`LADING_USE_CMD_MOX_STUB` to a truthy value such as `1` or `true` forces
publish pre-flight checks to be proxied through the cmd-mox inter-process
communication (IPC) server so that the suite can assert on
`cargo::<subcommand>` invocations without launching real tools. This pattern
keeps the tests faithful to real user interactions while still providing strict
control over command invocations. Use the same approach when adding new
end-to-end scenarios.

The end-to-end suite in `tests/e2e/` keeps git interactions real while stubbing
only `cargo` operations, using cmd-mox passthrough spies for `git status` when
publish runs with stub mode enabled.

The publish preflight registry preserves these passthrough spies when it adds
its own command doubles. `_is_passthrough_spy` is private to
`tests/bdd/steps/test_publish_infrastructure.py`; reuse it only for that
registry's cmd-mox doubles.

## Coverage generation

Both coverage lanes run the shared `generate-coverage` action from
`leynos/shared-actions`: `ci.yml` on pull requests only, for the ratchet, and
`coverage-main.yml` on pushes to main only, which owns main-branch coverage
generation and publication. Neither invokes slipcover directly any more.

Three inputs carry the whole of what this repository needs.

`language: python` overrides the action's manifest-based detection. lading
commits a synthetic root `Cargo.toml` as a fixture for its own
workspace-release scenarios (see [repository layout](./repository-layout.md));
it names `crates/` directories that do not exist on disk, so detection would run
`cargo llvm-cov nextest --workspace` against them and fail before any Python
ran. This is what the adoption waited on, along with a fix to the action making
the isolated coverage environment reach child processes, without which the
cmd-mox tests in `tests/unit/test_upload_release_wheels.py` cannot find the
executables they create.

`python-source: ./lading` holds the measured population to the package. It
reproduces the scope the bespoke `--source=./lading` invocation had, and makes
the old `--omit="*/.venv/*"` redundant: scoped this way, the two invocations
report the same 58 files at the same rates, so the ratchet baseline did not
move on adoption. The value is passed to slipcover unchanged as a single
`--source` argument.

`ci.yml` runs `generate-coverage` on pull requests only, with the ratchet on,
so they compare each run against a baseline held in the Actions cache. A push
to main is `coverage-main.yml`'s, which alone writes the baseline and uploads
to CodeScene, so its sole push-to-main trigger is the only writer in the cache
family. Caches saved on main are readable by every pull-request run. A drop of
more than one percentage point fails the run; a change within one point is
treated as noise and holds the baseline.

Artefact publication is split between the lanes. `ci.yml` passes
`publish-artefact: 'false'` and uploads nothing: the report stays on the runner.
`coverage-main.yml` leaves the input unset, so the action archives the report
that lane's upload step reads.

`make test-workflow-contracts` holds this by running `cv005-contracts check`,
the shared contract library in `leynos/shared-actions`, from the full commit
named by `CV005_CONTRACTS_REF` in the Makefile; `make test` depends on it and
CI runs it in its own step. A fix to a rule reaches this repository as a pin
bump. The target needs `uv`, which fetches the Python the library runs under,
and `.github/cv005.toml` holds `repository` and `interpreter = "3.14"`, which
makes every `generate-coverage` call pin `UV_PYTHON` to the repository's
baseline. `tests/workflow_contracts/test_cv005_wiring.py` holds the local
wiring, and [ADR-008](adrs/adr-0008-adopt-the-shared-cv005-contract-library.md)
records the decision.

The old invocation also ran pytest under `pytest-forked`. Nothing in the suite
depends on forking -- `make test` has always run plain pytest -- and the shared
action runs pytest through xdist instead.

`tests/workflow_contracts/test_coverage_ownership.py` pins the generation
inputs of this shape alongside the rules it still holds, since the two describe
one lane apiece and a reader checking either needs both.

Both lanes measure on one Python. The shared action chooses its interpreter
from its `python-version` input, then `UV_PYTHON`, then `.python-version`, then
the `python3` on `PATH`, which is the most recent `setup-python` step before
the call in its job. The shared CV-005 checker (`coverage.interpreter`, with
`interpreter = "3.14"` in `.github/cv005.toml`) requires every coverage call in
`ci.yml` and `coverage-main.yml` to pin `UV_PYTHON` to that version, no other
source to name another, and the version to sit inside `requires-python`. A
`setup-python` step guarded by `if:` or allowed to fail with
`continue-on-error` declares nothing. The ratchet baseline key already carries
the interpreter (`ratchet-baseline-<os>-py<major.minor>-`), so a lane on
another Python would miss its baseline rather than compare against the wrong
one; the contract turns that silent restart into a failure.

## Workflow pins and Dependabot

Dependabot owns the upgrade of GitHub Actions and reusable workflows, including
calls into `leynos/shared-actions`. Contract tests that assert a caller's exact
commit SHA create a lockstep dependency: every time Dependabot opens a bump PR,
the test fails until a human edits the pinned constant to match. That defeats
the purpose of automated dependency updates and turns a routine bump into a
manual chore.

Contract tests may still verify the _shape_ of a reusable-workflow caller. They
must not verify the specific SHA value.

A full SHA means that moving a tag cannot change which composite revision runs.
It does not control what that composite calls: a nested tag can still move, and
a pinned nested revision can be retired by GitHub without the composite's SHA
changing. `tests/support/retired_action_revisions.json` lists the revisions
known to be retired, and `tests/workflow_contracts/test_coverage_ownership.py`
refuses any workflow that names one. The check reads only what the workflows
name, so when GitHub retires a nested action, add it and each composite
revision that reaches it.

- Do assert the workflow references the correct reusable workflow path.
- Do assert the ref is pinned to a full 40-character commit SHA, not a
  mutable branch such as `main` or `rolling`.
- Do assert the expected `on:` triggers, least-privilege `permissions:`, and
  the inputs the caller relies on.
- Do not hard-code the current SHA value as an expected string. Match it with
  a pattern instead.
- Do not fail a test purely because Dependabot bumped the pinned SHA.

```python
import re

SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def test_uses_pinned_full_sha(caller_step):
    ref = caller_step["uses"].split("@")[-1]
    assert SHA_RE.match(ref), f"expected a 40-hex commit SHA, got {ref!r}"
```

If a workflow's behaviour genuinely depends on a feature only present from a
particular commit onwards, express that as a comment or a changelog note, not
as a test assertion on the SHA string.

## Changing the cuprum version

Unlike the workflow pins above, the cuprum pin is exact on every dependency
path, so a bump is a deliberate edit in six places rather than a resolution the
solver performs. Three sites declare it:

```text
# pyproject.toml, [project] dependencies
"cuprum==0.2.0b2",

# scripts/upload_release_wheels.py, PEP 723 block
# dependencies = ["cuprum==0.2.0b2", "cyclopts>=4.25.3"]

# scripts/format_markdown.py, PEP 723 block
# dependencies = ["cuprum==0.2.0b2", "cyclopts>=3"]
```

and three locks record it:

```bash
uv lock
uv lock --script scripts/upload_release_wheels.py
uv lock --script scripts/format_markdown.py
```

Each `uv run --script` entry point resolves its dependencies from its own PEP
723 block, independently of the project, so a script that is left behind keeps
running the old release while everything else moves. That is why both scripts
carry the pin and both locks are committed, rather than one standing in for the
other.

`tests/workflow_contracts/test_cuprum_selection.py` reads the expected version
from `pyproject.toml` and contains no version literal, so all six sites must
agree or the suite fails. Its freshness checks read the Git index rather than
the working tree, because `make build` and the standalone script runs all
re-lock silently: a stale lock is repaired before the suite sees it, so the
check can only fail against indexed state. Stage the lockfiles, then verify
with the test rather than assuming the tree is fresh: the check reads the
index, so a commit is not required first, and verifying before committing is
preferred. Rerun the distribution smoke recorded in the plan's
`Artefacts and notes` and update the version named in the documentation
afterwards.

Dependabot stays configured and will not move the pin on its own: a pull
request that edits `pyproject.toml` and `uv.lock` alone leaves the standalone
path behind, so the selection contract fails it. The red pull request is the
notice that a new release exists, not a merge candidate.

[ADR-006](adrs/adr-0006-align-cuprum-selection-across-dependency-paths.md)
records the policy and the reasoning behind it.

## Publishing a release

The release workflow runs on `v*.*.*` tag pushes and publishes each build to
PyPI first, then attaches the same distribution names to a GitHub Release. The
release build uses the shared pure-Python action: plain `uv build` creates the
sdist and then builds every wheel from it. Pull requests run the same action;
the build check fails unless there is exactly one `.tar.gz` sdist and at least
one wheel.

Before enabling tagged publication, configure Trusted Publishing once:

- Create a GitHub Actions environment named `pypi`. Its URL is the lading
  project page on PyPI. Apply any repository-specific approval or branch
  protection rules to that environment.
- On PyPI, add a Trusted Publisher for the `leynos/lading` GitHub repository,
  workflow `.github/workflows/release.yml`, and environment `pypi`.
- Keep the PyPI job's `id-token: write` permission and do not add a PyPI token
  secret. The job requests an OpenID Connect token at publish time.

A tag run follows three jobs:

1. `build-dist` builds the sdist and wheels and uploads them as `wheels-pure`.
2. `publish-pypi` collects every wheel and requires exactly one sdist. The
   standard-library staging script queries PyPI's PEP 691 project index. It
   skips each exact filename already listed, logs a notice, and treats HTTP 404
   as an empty project. Network failures, HTTP 429, and HTTP 5xx responses are
   retried; other HTTP errors fail the job. `uv publish --check-url` checks the
   index again while publishing, and Trusted Publishing supplies credentials.
   If no files remain, the step succeeds without invoking `uv`.
3. `release` runs only after PyPI succeeds. It creates or refreshes the GitHub
   release, uploads local filenames not already attached, then clears the draft
   flag. The uploader runs with `uv run --locked --script`, using the
   checked-in cuprum lockfile.

Release notes are checked in at `.github/release-notes/<tag>.md`. When the file
exists, the workflow creates a new draft with `--notes-file`, or refreshes an
existing release's notes with `gh release edit --notes-file`, so a rerun or a
draft created earlier still receives the reviewed text. A tag without a notes
file keeps the previous behaviour: generated notes for a new release and no
note change for an existing one. The v0.4.0 file carries the upgrade warning
for the staging copies earlier releases left behind and the
`lading clean --remove` remedy. It is not used until v0.4.0 is tagged, which
remains gated on cuprum 0.2.0 final.

Filename checks make a repeated tag safe. PyPI and GitHub each skip names they
already hold, and neither target overwrites an existing file. A rebuilt sdist
or wheel can have different bytes under the same filename: filename presence
wins, and this workflow does not compare or reconcile the bytes across targets.
`--check-url` provides a second PyPI check after staging; it does not make
rebuilds byte-identical. If PyPI partially accepts a run, rerun the same tag to
publish the remaining names. If GitHub attachment fails, the draft remains;
rerunning the tag skips attached files and retries the rest. The jobs are
serialized by tag and are not cancelled when another run is queued.

`uv publish` does not upload PEP 740 attestations. Tag-to-project-version
validation and distribution attestations remain possible follow-ups. The
workflow does not block tags based on the cuprum version, so retain the release
procedure: no final lading 0.x release until cuprum 0.2.0 final is available.

[ADR-009](adrs/adr-0009-pypi-first-distribution-publication.md) records the
decision and trade-offs. It amends
[ADR-005](adrs/adr-0005-release-wheel-publication.md), which documents the
original GitHub-only wheel uploader. The workflow contracts are in
`tests/workflow_contracts/test_release_workflow.py`; checked-in collection,
staging, and publication steps run against scratch directories and stand-in
tools from `tests/workflow_contracts/test_release_steps.py`, and the
release-creation and note-refresh step from
`tests/workflow_contracts/test_release_gh_steps.py`. `make test` runs all three
sets.

The GitHub uploader keeps its process boundary separate from publication policy.
`scripts/upload_release_wheels.py` is the PEP 723 command-line edge and
composition root. `scripts/release_wheel_upload.py` discovers wheels and
sdists, skips attached names, and reports outcomes. `scripts/release_port.py`
defines the domain-facing `ReleaseAssetStore` protocol and
`ReleaseOperationError`. `scripts/release_gh.py` provides the
`GitHubReleaseAssets` adapter. It owns `gh` argument construction, JSON
decoding, process-result handling, and translation to `ReleaseOperationError`;
its cuprum catalogue allows only `gh`. `scripts/release_span.py` records
bounded per-invocation telemetry. The staging script is separate and uses only
the Python standard library; it has no third-party credential-time dependency.

The policy depends on `ReleaseAssetStore`, while the composition root binds
`GitHubReleaseAssets` to the upload operation:

```python
_ASSETS = GitHubReleaseAssets()
_PRODUCTION = Dependencies(upload=partial(upload_distributions, assets=_ASSETS))
```

The PyPI index query writes a notice for each retry with its attempt and delay,
then a bounded outcome summary with attempts, retries, elapsed milliseconds,
and a failure category or HTTP status. It omits the index URL, response body,
and distribution names.

Tests inject the runner, clock, and output sink. The step writes a bounded
summary to stderr and `GITHUB_OUTPUT`:

```plaintext
release_wheel_upload {"discovery_seconds": 0.0, "outcome": "success", "upload_seconds": 0.4, "distributions": 2}
```

The `Outcome` values are `success`, `no-distributions`, `missing-directory`,
`not-a-directory`, `unreadable-directory`, and `upload-failed`. The summary
contains no tag, path, filename, or error text. `release_span.py` emits one
bounded record per `gh` invocation, including failures, without recording
arguments or output streams.

## Staged workspace lifetime

`lading publish` copies the workspace before packaging. That copy is tens of
gigabytes, so its lifetime is bounded explicitly rather than left to the
process: `publish_staging.staged_workspace` is a context manager whose exit
removes the tree on success, on exception and on `KeyboardInterrupt`, and
`publish.run` wraps the whole publication in it.

`prepare_workspace` remains for callers that cannot express that scope. Its
cleanup runs from `atexit`, which is weaker: a terminated process never reaches
it.

Termination is handled separately. `publish_staging` tracks the trees this
process owns in `publish_staging_cleanup._ACTIVE_STAGING_ROOTS`, from before
the copy starts until after its removal succeeds. Both bounds matter, and both
are long windows: copying a workspace takes minutes, and so does removing one.
Registering after the copy returned would leave a partial tree behind for
exactly the interruption this exists to survive, and discarding the target
before the removal completed would hide a failed removal from every later
attempt.

A removal that fails is reported and the target stays tracked. It is never
raised out of the context manager's exit, because that exception would replace
the publish failure the caller is waiting on, nor out of the signal handler,
because the termination matters more than the tree.
`install_termination_cleanup` installs a `SIGTERM` handler that removes them
and then re-raises the signal under its default disposition, so cleaning up
does not swallow the termination. It is installed from `lading.cli.main` rather
than on import, for the same reason the metrics summary's `atexit` hook is
registered there ([ADR-004](adrs/adr-0004-in-process-metrics-backend.md)):
exit-time behaviour should be a visible lifecycle decision rather than an
import side effect.

Two safeguards keep this honest.
`tests/e2e/test_staging_cleanup_on_termination.py` signals a real process
driving lading's own staging and then looks at the filesystem. It covers
termination during the copy as well as after it, and it includes the negative
control, so it measures the handler rather than something the interpreter would
have done anyway. An autouse fixture in `tests/conftest.py` points both
`tempfile.tempdir` and `TMPDIR` at a per-test directory and fails any test that
leaves a `lading-publish-*` tree behind, which is how a single helper test came
to leave 3,925 directories on a shared host (issue #269). Both are needed:
`tempfile` caches its directory on first use, so the variable cannot redirect
this process mid-session, and the attribute is process-local, so it cannot
redirect the lading subprocesses the command-line scenarios start.

At the command-line level, `tests/bdd/features/cli.feature` asserts that a
publish leaves nothing at the staging path it printed, and the patch-stripping
scenarios pass `--keep-staging` because they read the staged manifest after the
run. Those scenarios redirect `TMPDIR` for the subprocess so the copy they ask
to keep is still removed with the test.

## The clean command

`lading clean` sweeps what earlier releases left behind. Its whole design is
about what it must not delete, because it is the one command in the tool that
removes directories the user did not name.

It considers only the immediate children of one directory, only names carrying
`publish_staging.STAGING_PREFIX`, and only real directories. Symbolic links are
refused rather than followed. There is no resolved-parent check, and the
absence is deliberate: once links are refused and the search does not recurse,
such a test can never fail, and an unreachable safety check is worse than none
because a reader trusts it.

The prefix is imported from `publish_staging` rather than repeated. The two
must not drift: a publish that changed its prefix would leak trees no clean
could find, and a clean carrying its own copy of the string would not notice.
`tests/unit/test_clean.py` asserts the two are the same object, so a copied
literal fails.

Reporting is the default and `--remove` names the exception, the same shape as
`--keep-staging` on the publish command. Each guard is proved by a mutation
that removes it: dropping the prefix test, dropping the symlink test, making
the search recursive, and removing the report-only default each fail exactly
the cases that name them.

### Claiming a staging tree across processes

The scope rules above say nothing about _time_. A staged tree belonging to a
running publish is indistinguishable, by name and by shape, from one abandoned
by a release that never cleaned up, and the publish is in another process, so
`publish_staging_cleanup._ACTIVE_STAGING_ROOTS` cannot answer for it.

`staging_lock` closes that. `publish_staging_tree.normalize_build_directory`
claims each tree it creates with `mkdtemp`, opening `.lading-staging-lock`
inside it and taking an exclusive non-blocking lock that the process holds for
the tree's life; `clean.run` takes the same lock through `hold_for_removal` and
**holds it across** the `shutil.rmtree`, skipping the tree if it cannot take
it. One module wraps both platforms: `lading.utils.file_lock` uses
`fcntl.flock` on POSIX and `msvcrt.locking` on Windows.

### File locks (`lading.utils.file_lock`)

`set_exclusive_lock(handle, *, locked=...)` is the platform primitive shared by
`lading.commands.staging_lock` and `lading.commands.bump_workspace_write_lock`.
On POSIX it applies `fcntl.flock(LOCK_EX | LOCK_NB)`, and on Windows it seeks
to the start of the file and applies `msvcrt.locking` over one byte. Both are
non-blocking: a failed acquisition raises the platform error unchanged, so
callers decide whether to wait, retry, or report.

The caller owns the handle. It must open the file in binary mode, keep it open
for as long as the lock is held, and release the lock with `locked=False`
before closing; the module never closes a handle it was given. A handle closed
without that release drops the lock implicitly on both platforms, so the
`locked=False` call belongs in the same `finally` that closes the handle.

Holding rather than asking matters because asking and deleting are two moments,
and a publish can claim the tree in between. Windows is the exception and is
safe for a different reason: an open handle inside a directory stops that
directory being deleted there, so the claim cannot be held across the removal,
but the same rule means a live publisher's own handle makes the removal fail
rather than succeed. There is no bare "is it in use" query: probing the lock
takes it, and the answer is stale the moment it is returned, so tests and
callers alike ask through `hold_for_removal` and read the yielded flag.

`claim` returns whether it succeeded. The lock is a courtesy, so a filesystem
that will not lock must not stop a publish, but that trade is only defensible
if the publish knows it is unprotected: staging logs a warning naming the tree
a concurrent `lading clean --remove` could take, and carries on.

A publish told to retain its staged tree releases the claim when its block
ends. The tree stays; the claim does not, because no publish is reading it any
more, and holding on would keep a descriptor open for the life of a
long-running caller and make a later sweep skip a tree nothing is using.

A lock rather than a recorded process identifier, because a marker file fails
in both directions. A reused identifier makes a dead owner look alive, and a
publish killed outright leaves a marker that would make its tree permanently
unremovable, which is the exact leftover this command exists to sweep. A
kernel-held lock is released when its holder dies however it dies, so there is
no stale state and nothing to time out. A tree with no lock file predates the
mechanism and stays removable.

`tests/unit/test_staging_lock.py` proves this across real process boundaries,
because no in-process test can: a holder subprocess signals readiness on its
standard output rather than the tests sleeping. Seven mutations, each failing
one case: `clean` not consulting the claim leaves the live-holder case deleting
a tree in use; a claim that outlives its holder leaves the killed-holder case
unable to sweep an abandoned tree; staging not claiming what it creates fails
the publisher case; not releasing before removal fails it on the registry
assertion, which stands in for the Windows behaviour POSIX does not exhibit;
dropping the removal claim before the `rmtree` rather than after fails the case
that asks a separate process what it sees at the instant of deletion; `claim`
returning nothing fails the reported-failure case; and staging discarding that
result fails the case that reads the warning.

## Doctests

`make test` runs `pytest -v --doctest-modules`, so the examples in module and
function docstrings are executed, not merely displayed. Before the flag was
added the repository held 342 example lines across 45 files and ran none of
them; adding it collected 140 further test items, taking collection from 977 to
1117.

Write examples that run. An example using names the reader cannot see, such as
an undefined `plan` or `config`, fails collection now rather than quietly
misleading. Where a runnable example would be disproportionate or harmful --
staging copies an entire workspace, so an executable example would leave a
staged tree behind on every run -- use an indented `.. code-block:: python`
illustration instead, and say why in the surrounding prose.

Prefer either of those to `# doctest: +SKIP`. A skipped example is not compiled
and not run: an example containing invalid Python and a wrong expected result
still reports as skipped. The 50 skipped examples in this repository are
unverified text that looks verified, which is the failure mode the flag exists
to remove.

## Property-based testing

[Hypothesis](https://hypothesis.readthedocs.io/) is a development dependency
used for property-based tests in the publish, bump, lockfile, and
workspace-utility test suites. Add Hypothesis to new test modules with:

```python
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
```

Property-based tests in the publish suite use
`@settings(max_examples=20, suppress_health_check=[HealthCheck.function_scoped_fixture])`
to keep continuous integration (CI) fast while still exercising a range of
inputs.

`tests/conftest.py` registers and loads a `lading` Hypothesis profile with
`deadline=None` for every local and CI run. No property in this suite asserts
how long its work takes, so Hypothesis's 200 ms per-example deadline would only
turn host load into false `DeadlineExceeded` failures (issue #270). Do not
repeat `deadline=None` in a test; the suite profile already supplies it. A
deliberate local deadline needs a comment stating why that test's duration is
the property under test, and a genuine performance bound should be asserted
explicitly rather than through Hypothesis's deadline. An explicit
`--hypothesis-profile` replaces the suite profile, and the separate 30-second
`pytest-timeout` limit in `pyproject.toml` still applies. The suite requires
`hypothesis>=6.139.0,<7`, because the suite profile reads
`settings.get_current_profile_name()`, which earlier 6.x releases do not
provide.

### Filesystem-backed properties

The suite profile disables the deadline for the whole run. When an explicit
`--hypothesis-profile` replaces it, properties whose examples perform real
filesystem I/O still opt out explicitly through
`tests.helpers.hypothesis_settings.filesystem_property_settings`, because for
them the elapsed time measures disk latency and cold import cost rather than
the invariant. On a loaded machine a single example can take several times the
deadline, so the failure says nothing about the code under test. The
manifest-selection property took 281 ms on a cold first example and 51 ms on a
warm rerun.

Use the factory only when every example creates, rewrites, scans, resolves, or
removes real files or directories:

```python
from tests.helpers.hypothesis_settings import filesystem_property_settings


@given(data=st.data())
@filesystem_property_settings(
    max_examples=20,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_manifest_selection_matches_naive_reference(tmp_path, data): ...
```

The factory always sets `deadline=None`. It passes `max_examples` and
`suppress_health_check` through only when the caller supplies them; anything
omitted is inherited from the active profile. Inheritance matters beyond
budgets: the `ci` profile suppresses `HealthCheck.too_slow`, so forcing an
empty suppression list would re-enable a health check the profile had turned
off. Pass an explicit sequence, including an empty one, to choose suppressions
yourself.

The factory does not change `settings.default`, register or load a profile, or
alter any other property's settings. Whether an in-memory property is timed
remains the active profile's decision, and the suite profile is the one this
repository loads by default.

Building `Path` objects under `tmp_path` without touching the disk does not
qualify. `tmp_path` alone does not establish filesystem work; the property must
actually read or write through it in each example.

Opting out of the deadline does not opt out of health checks. Filesystem access
alone does not need `HealthCheck.function_scoped_fixture`. Pass that
suppression only when the property reuses a function-scoped fixture such as
`tmp_path` across examples, because suppression silences the warning without
resetting any state. Omit the argument to inherit the profile's suppressions;
pass an explicit sequence to replace them.

Example isolation remains the property's responsibility. Use one of these
patterns, and keep the chosen pattern visible in the test:

- Create a `tempfile.TemporaryDirectory()` inside each example.
- Reset a shared `tmp_path` explicitly at the start of every example.
- Write idempotently, so a repeated example overwrites the same paths rather
  than accumulating stale state.

Subprocess-bound properties do not use this factory; their cost is process
startup rather than ordinary filesystem latency.

## Working-directory test helper (`tests/helpers/cwd.py`)

Tests that change the process working directory must call
`chdir_for_test(monkeypatch, path)` instead of `monkeypatch.chdir(path)`
directly. The helper creates the placeholder source directory required by
mutmut's instrumentation before changing directory, while preserving pytest's
automatic restoration of the original working directory.

Reuse this helper for every unit, integration, behavioural, or end-to-end test
that changes the process working directory. This keeps
current-working-directory behaviour covered without causing mutmut's baseline
run to fail before it can generate mutants.

## CLI entry-point test helper (`tests/helpers/cli_entrypoints.py`)

Process-level CLI tests exercise the two launch routes a user has:
`python -m lading.cli` and, when the package is installed, the `lading` console
script. The helper owns that choice:

- `ENTRY_POINT_KINDS` lists `"module"` and `"console-script"` for pytest
  `params`.
- `entry_point_argv(kind)` returns the argv prefix for one route; the
  console-script route skips the test when the script is not installed.
- `console_script()` returns the installed script path or `None`.

`tests/e2e/test_cli_entrypoint_contract.py` and
`tests/e2e/test_users_guide_example.py` both parameterize on
`ENTRY_POINT_KINDS`, so a packaging or entry-point regression cannot pass one
route only.

`tests/helpers/tested_examples.py` loads marked console examples and owns the
`MarkedExample` record; `tests/helpers/markdown_fence_scan.py` supplies the
container-aware fence scanning. The loader is strict by default and rejects an
unmarked fence. `load_tested_examples(path, require_markers=False)` skips
unmarked fences instead, which is how the users' guide example test reads a
guide that still carries older fences.

## mutmut sandbox inputs (`[tool.mutmut] also_copy`)

mutmut runs the suite from a copied `mutants/` tree. It copies the source, the
test suite, `pyproject.toml`, `setup.cfg`, and root `test*.py` files by
default; anything else a test reads relative to the repository root must be
declared in `[tool.mutmut] also_copy`. A missing input fails the baseline
before mutmut writes `mutants/mutmut-stats.json`, which is why the contract
below asserts the real copied tree rather than trusting the TOML list.

| Input        | Consumer                                                                                                      |
| ------------ | ------------------------------------------------------------------------------------------------------------- |
| `docs/`      | `tests/unit/test_users_guide.py` reads `docs/users-guide.md`                                                  |
| `scripts/`   | lint-environment reads `scripts/publish-check/bin/cargo`; cuprum and release contracts read the script locks  |
| `uv.lock`    | the cuprum-selection contract checks it against `pyproject.toml`                                              |
| `.github/`   | workflow contracts read `.github/workflows`, `.github/actions`, and `.github/cv005.toml`                      |
| `Makefile`   | lint-target, lint-environment, pylint-tier, CV-005, source-discovery, and duplication contracts run `make -n` |
| `.gitignore` | the lint-environment contract reads its ignore entries                                                        |

Add a new root-relative reader to both `[tool.mutmut] also_copy` and the
`INPUT_CONSUMERS` mapping in
`tests/workflow_contracts/test_mutmut_sandbox_inputs.py`. The test asserts
membership and existence in whichever tree pytest runs from, so it fails in the
checkout when the declaration is missing and in the sandbox when the copy did
not happen.

To verify a change to this list, build a fresh sandbox with mutmut 3.6.0. Delete
`mutants/` and `.mutmut-cache` first: mutmut skips copy targets that already
exist, so a stale sandbox can hide a missing input.

```sh
rm -rf mutants .mutmut-cache
uv run --with mutmut==3.6.0 mutmut run 'lading.utils.path.*'
```

That command is the full baseline: it copies the tree, runs the statistics
pass, then mutates the targeted glob. A missing input stops it before
statistics are written. Compare the copied tree next; no output means the
sandbox carries the revision under test.

```sh
diff -r .github mutants/.github
cmp Makefile mutants/Makefile
cmp .gitignore mutants/.gitignore
```

Then run the named contract from inside `mutants/` with an empty
`MUTANT_UNDER_TEST`, plus the Makefile checks. The copied source carries
mutmut's trampolines, so the sandbox run needs mutmut importable; pass it as an
overlay with `--with` rather than relying on the project environment.

```sh
(
  cd mutants
  MUTANT_UNDER_TEST= uv run --with mutmut==3.6.0 pytest \
    tests/workflow_contracts/test_mutmut_sandbox_inputs.py
  make -n lint
  MUTANT_UNDER_TEST= uv run --with mutmut==3.6.0 pytest \
    tests/test_pylint_tier_contract.py
)
```

The subshell keeps the caller in the checkout: the last two commands must run
inside the sandbox to read its copied `Makefile`, while the checks below read
the sandbox by relative path. The last two confirm the copied `Makefile` still
expands and parses.

Finally, confirm the baseline wrote statistics and that the targeted glob
executed. `mutmut results --all true` prints `<mutant>: <status>` for every
generated mutant, and `not checked` means pending, so filter to execution
outcomes: `skipped`, `no tests`, and `not checked` entries did not run and are
excluded from the sample. The sample must contain at least one `killed` or
`survived` mutant.

```sh
test -s mutants/mutmut-stats.json
uv run --with mutmut==3.6.0 mutmut results --all true \
  | grep -E ': (killed|survived)$'
```

To prove an entry is load-bearing, remove it from `also_copy`, delete the
sandbox, and run the baseline again. The statistics pass must stop with the
missing path named, for example a `FileNotFoundError` for `mutants/Makefile`,
and `mutants/mutmut-stats.json` must not be written. Running
`test_mutmut_sandbox_inputs.py` inside that sandbox then names the input, its
consumer, and the `[tool.mutmut] also_copy` declaration to fix.

`test_mutmut_sandbox_inputs.py` runs during pytest; it is not a pre-collection
preflight. If an earlier collection error stops the session, the contract never
runs and its richer message is not produced, leaving only the underlying
failure in the step log. The pinned shared workflow uploads the results listing
and the statistics file, but not a dedicated baseline log, so a run that fails
before statistics exist leaves no artefact that names the absent input. Closing
that gap -- a preflight that reports the missing declared input and a retained
baseline log -- is tracked separately in
[shared-actions#590](https://github.com/leynos/shared-actions/issues/590) and
[shared-actions#591](https://github.com/leynos/shared-actions/issues/591). The
mutation workflow also does not install `makeutil`, so the two Makefile-parser
tests skip there; `make test` and CI still provision and verify it, and
provisioning it in the mutation environment is part of
[shared-actions#591](https://github.com/leynos/shared-actions/issues/591).

## Bump preflight test infrastructure

Command-level preflight tests drive `lading.cli` in process and assert that a
rejected plan changes nothing.

- `tests/helpers/fs_snapshot.py` records a non-following tree snapshot with
  `scandir` and `lstat`. Symlinks record their target text rather than being
  followed, and only regular files are opened, so a special file cannot block a
  snapshot. `changed_paths` compares two snapshots.
- `tests/helpers/recording_runner.py` journals every command, serves
  `cargo metadata` and `cargo update` from a fixture, and reports Git discovery
  as an empty tracked-lockfile set. Install it with
  `runner.install(monkeypatch)`, which replaces `lading.cli._select_runner` for
  the test.
- `tests/helpers/bump_cli_workspace.py` materializes a real workspace and the
  matching Cargo metadata payload, so the stub and the filesystem cannot drift
  apart. Use `WorkspaceOptions` for members, a root package, README adoption,
  documentation globs, and lockfile manifests.

Place a valid member before each invalid input, snapshot the workspace and an
external sentinel, and assert both are unchanged after the rejection. The
real-Cargo lane in `tests/integration/test_bump_confinement_cargo.py` uses an
isolated `CARGO_HOME` and `CARGO_NET_OFFLINE=true`; it is the evidence for the
read-only `cargo metadata --no-deps` contract.

The Cargo-configuration trust lane lives in
`tests/integration/test_bump_cargo_trust_cargo.py`. It runs the installed
`cargo` against a hand-built directory registry so an approved source
replacement resolves offline. The default case proves the refusal writes
nothing (file bytes, not only the inventory, are compared). The trusted case
calls `bump.run` with `BumpOptions(trust_workspace_cargo_config=True)` — the
library entry point, not the CLI flag — and asserts a live `cargo update`
succeeds; CLI flag handling is covered separately by `tests/unit`. The trusted
case skips when the host ancestry carries Cargo configuration, because the
trust decision probes every real ancestor.

## Bump documentation test infrastructure

- `tests/helpers/lockfile_stub.py` exports
  `install_lockfile_stub(monkeypatch)`, which replaces lockfile discovery,
  planning, and regeneration with no-ops for manifest-focused bump tests.
  `tests/unit/conftest.py` applies it to the modules named in
  `_LOCKFILE_STUB_MODULES`; a module outside that list can install it from a
  local autouse fixture.
- `tests/bdd/steps/documentation_config_fixtures.py` owns the
  `bump.documentation.globs` and `bump.documentation.exclude` configuration
  steps. `tests/conftest.py` registers it in `pytest_plugins`.
- `tests/unit/test_documentation_config.py` owns the configuration parsing tests
  for the documentation table, including coercion and diagnostics.

## Publish test infrastructure (`tests/unit/publish/conftest.py`)

The publish unit-test conftest exports the following shared helpers:

| Symbol                                 | Purpose                                                                               |
| -------------------------------------- | ------------------------------------------------------------------------------------- |
| `CARGO_PACKAGE`                        | `("cargo", "package", "--allow-dirty")` — expected package command tuple              |
| `CARGO_PUBLISH`                        | `("cargo", "publish", "--allow-dirty")` — expected live-publish command tuple         |
| `CARGO_PUBLISH_DRY_RUN`                | `("cargo", "publish", "--allow-dirty", "--dry-run")` — expected dry-run command tuple |
| `make_crate(root, name, ...)`          | Build a `WorkspaceCrate` under `root` with an on-disk `Cargo.toml`                    |
| `make_workspace(root, *crates)`        | Build a `WorkspaceGraph` for the given crates                                         |
| `make_config(**overrides)`             | Build a `LadingConfig` with test defaults                                             |
| `make_preflight_config(**overrides)`   | Build a `PreflightConfig` with test defaults                                          |
| `make_dependency_chain(root)`          | Return an alpha→beta→gamma three-crate chain                                          |
| `make_n_crate_chain(root, count)`      | Return a linear chain of `count` crates named `crate_0`…`crate_{n-1}`                 |
| `CallTrackingRunner`                   | Recording runner that captures `(command, cwd)` pairs without side effects            |
| `plan_with_crates(tmp_path, crates)`   | Plan publication for crates without workspace I/O                                     |
| `prepare_staging_root(plan, base_dir)` | Create staged crate directories matching a plan                                       |

`make_n_crate_chain` raises `ValueError` when `count < 1`. Use it in
parametrized and property-based tests that must exercise arbitrary chain sizes.

`CallTrackingRunner` is a callable class. Inject it as `command_runner` in
`PublishOptions`. After the run, inspect `.calls` for the ordered list of
`(command_tuple, cwd)` pairs.

## Bump command internals

### README formatting

`lading.commands.bump_readme_format.ReadmeFormatter` runs
`bump.readme.format_command` over an adopted README on a temporary copy outside
the workspace. It takes the command, the workspace root, a `CommandRunner` and
the environment that names the temporary directory. Only README preparation in
`bump_prepare` calls it, and `ReadmeFormatError` rejects the plan before any
write. `bump.run` refuses a configured command unless
`BumpOptions.trust_readme_formatter` is set, before the write lock, Cargo or
any write.

`lading.commands.bump` coordinates a prepare-then-commit workflow. Keep
user-facing summary construction in `lading.commands.bump_output` rather than
formatting messages inline in the workflow.

### Confinement preflight modules

`lading/utils/confinement/` owns the shared filesystem policy. `errors` defines
`BumpPreflightError` and its unsafe, examination, and missing-target subclasses;
`patterns` validates workspace-relative patterns under POSIX and Windows
spellings; `walk` performs the `lstat` component walk and canonical containment
proof; `glob` expands patterns with `scandir` without following links. The
package is bump-scoped by its error vocabulary, but the checking helpers hold
no bump state and may be reused by another command that supplies its own error
base. Callers import from the package root (`lading.utils.confinement`), not
from the private modules.

`lading/workspace/confined_discovery.py` owns bump discovery.
`load_bump_workspace` validates the declared member and exclusion patterns
before any Cargo invocation, calls `load_cargo_metadata` with
`query=MetadataQuery(no_deps=True)`, and validates every reported member
manifest before `build_workspace_graph` reads it. Publish discovery is
unchanged and continues to use `lading.workspace.load_workspace`.

`lading/commands/bump_plan.py` owns the frozen `BumpPlan`/`PlannedWrite`
models, the deterministic commit order, and the `BumpChanges` projection;
`lading/commands/bump_plan_builder.py` owns the `PlanBuilder` proposal sink.
`lading/commands/bump_prepare.py` owns preparation of manifests, documentation,
and adopted READMEs. `bump_pipeline` only orchestrates: prepare, then commit,
then regenerate. A new bump target kind must be added to preparation and to
`commit_plan`, never written directly from a pipeline stage.

#### Cargo configuration trust

The Cargo-configuration boundary is split by responsibility, and each module
has one owner:

- `lading/commands/bump_cargo_config_probe.py` selects the files Cargo would
  read from a probed directory and reads one file into a parsed document plus a
  digest from the same bytes. It owns `ConfigSource`, `SelectedConfig`,
  `CargoConfigCandidates`, `config_file`, `examine_or_none`, `is_regular_file`,
  and `load_source`.
- `lading/commands/bump_cargo_config_includes.py` owns one file's `include`
  grammar: `included_path`, `scan_includes`, how an entry becomes a path, and
  the shared per-entry source bound.
- `lading/commands/bump_cargo_config_sources.py` owns the graph walk:
  `select_config`, the include traversal, and the depth bound.
- `lading/commands/bump_cargo_trust.py` owns the trust decision
  (`establish_cargo_trust`): it refuses or approves each selected source by
  provenance and records a `CargoTrustSnapshot`.
- `lading/commands/bump_cargo_freshness.py` owns the rechecks
  (`require_fresh_trust`) and the shared system-location probe.
- `lading/commands/bump_cargo_temp.py` owns temporary-parent selection and the
  post-allocation containment recheck.
- `lading/commands/bump_cargo_session.py` owns the private `CARGO_HOME`, the
  replacement environment, and the Cargo-only wrapping of the runner.
- `lading/commands/bump_cargo_config_overlap.py` owns the write-plan overlap
  check against the approved configuration.
- `lading/commands/bump_cargo_wiring.py` binds the discovery runner and the
  lockfile repository to one session, recognizing the built-in lockfile adapter
  by its exact type.
- `lading/cli_bump.py` is the CLI adapter: `cli.bump` validates flags and
  forwards to `cli_bump.run_bump`, which calls `bump_command.run`.

Keep the trust decision in `bump_cargo_trust` and the rechecks in
`bump_cargo_freshness`; do not fold policy into the session or the wiring
modules. `cli.bump` no longer preloads the workspace: discovery runs inside the
session, through the same confined runner the lockfile work uses. Add a new
approvable source kind to `bump_cargo_config_sources` and the role table in
`bump_cargo_trust._APPROVABLE_ROLES`, not to a rename check.

### Documentation previews and diff rendering

`lading/commands/bump_preview.py` owns `DocumentationPreview`, the frozen
record pairing the raw text a documentation rewrite read with the complete text
it proposes. Both `bump_prepare` and `bump_output` import it at runtime; the
`BumpChanges.document_previews` annotation must resolve for CrossHair, so a
typing-only import would silently narrow the model checker to the empty
default. The `pyproject.toml` per-file exception for
`typing-only-first-party-import` records that reason.

`bump_prepare.prepare_documentation` passes `PlanBuilder.read_raw` as the
reader to the internal `bump_docs._prepare_documentation_updates_with_sources`.
That read uses `newline=""`, so CRLF and lone-CR sequences survive for the
diff, and each `DocumentationUpdate` returns the exact source text the rewrite
consumed alongside the LF proposal and a `changed` flag. The worker returns a
`DocumentationPass` holding one update per **selected** file — unchanged files
included, so the report can state how many files were examined — plus the
surviving references and the checked count. The stage passes that source to
`PlanBuilder.propose(..., observed=source)`, so neither the preview nor the
proposal comes from a second, possibly different read. The stage records the
preview only when `propose` reports that a write remains. `propose` removes any
recorded preview when it removes a write that a later stage restored, and both
are keyed by the target's filesystem identity rather than its spelling. The
exported `prepare_documentation_updates` keeps its established `(path, text)`
rows, projects the worker's changed updates, and omits unchanged files.
`BumpPlan` and `BumpChanges` carry the previews in preparation order; the
renderer sorts them. They also carry `documentation_checked` and
`remaining_references`, which `bump_prepare._previous_versions` derives from
the non-excluded workspace crates minus the target version.

`lading.commands.bump_output.LockfileStage` records what the lockfile stage
did, or would do, so the no-change message can distinguish a skip from a
disabled configuration. `bump_pipeline._lockfile_stage` is its only producer:
`DISABLED` when `rebuild_lockfiles` is not true, `SKIPPED` when regeneration is
enabled but `_plan_lockfiles` returned no plan, and `REGENERATED` when a plan
exists. `changes_from_plan` defaults to `DISABLED` for callers that never
consult it.

`lading/commands/bump_diff.py` owns `format_documentation_diff` and
`sorted_documentation_previews`. The renderer sorts by `str(path)`, splits file
lines only at CR and LF while keeping each terminator, and passes the two line
lists to `difflib.unified_diff(..., lineterm="\n")`. It marks unterminated
lines with `\ No newline at end of file` and selects a CRLF or CR notice from
the original terminators. It is a pure function of the previews, the workspace
root, and the required keyword-only `checked` count, which the no-diff sentence
names.

### Shared line model and newline normalization (`lading/utils/text.py`)

`lading/utils/text.py` owns `source_lines(text)` and `normalize_newlines(text)`.
`source_lines` splits on CR, LF, and CRLF only, so reported line numbers agree
with MarkdownIt token maps; `str.splitlines` would also split on U+2028 and
misalign them. Its consumers are the fence renderer, the marker module, and the
previous-version advisory. `normalize_newlines` is the single shared conversion
for bump preparation and planning. It replaces CRLF sequences, then lone CR
sequences, with LF.

Its callers are the documentation worker in `lading/commands/bump_docs.py`,
which normalizes the source before the fence rewrite, and `PlanBuilder.propose`
when an `observed` text is supplied, which normalizes the snapshot before
comparing it with a restore candidate. `PlanBuilder.read_raw` keeps the raw
terminators, so a `DocumentationPreview` still shows a CRLF or lone-CR source
exactly as it appears on disk, while the rewrite and the restore comparison
work on LF text.

`BumpOptions.diff` is a keyword-only flag that requires `dry_run`.
`lading.commands.bump.validate_bump_options(options)` is the public validator:
it raises `BumpOptionsError` when `diff` is set without `dry_run`. Its three
callers are `cli.bump`, `bump_command.run`, and `bump._initialize_bump_context`
(which also applies it before any preparation stage). `cli.bump` validates
before workspace discovery and root resolution, so a non-workspace directory
still receives the flag diagnostic; `cli_entrypoint.main` writes the message to
stderr and exits 1.

`lading.commands.bump_output` is the sole owner of `BumpChanges` and all bump
result-message formatting; `bump.py` imports these helpers and must not
re-declare them. The `BumpChanges` record includes manifests, documentation
files, transposed readmes, and lockfiles that changed during a bump run.
Changed-category descriptions join with an Oxford comma for three or more
categories (for example, "2 manifest(s), 1 readme file(s), and 1 lockfile(s)").

`lading.commands.bump_readme` owns workspace README adoption during
`lading bump`. The module copies the workspace `README.md` into each crate that
sets `readme.workspace = true`, rewrites relative Markdown links so they
resolve from the crate directory, and leaves absolute URI targets unchanged.
Markdown links in fenced code blocks, indented code blocks, and inline code
spans are preserved verbatim.

### Documentation command rewriting

`lading.commands.bump_commands` owns the documentation command pass. It
recognizes `cargo add`, `cargo install`, and `cargo binstall`, produces span
edits, and reuses `bump_docs_markdown.replace_markdown_fences`. The pass is
opt-in through `[bump.documentation].command_languages`.

- `bump_command_tokens` owns lossless shell tokenization and the editable-span
  rule: only a bare token or one matching quote pair is editable, and a
  backslash marks a token unsafe.
- `bump_command_grouping` owns logical command splitting, line continuations,
  comments, and shell operators.
- `bump_command_arguments` owns positional and version-flag classification,
  including ineligible positionals after `--` and optional option operands.
- `bump_command_options` owns the per-subcommand value-option vocabulary,
  including options with optional operands.

`lading.config_documentation` owns the `[bump.documentation]` record and
`DocumentationConfig`. Its `command_languages` value uses the shared
`lading.config_validation` coercion, which lower-cases and de-duplicates
entries and rejects blank, whitespace, backtick, and `toml` values.

The `bump_docs_markdown` contract changed with this pass. `render_fence` no
longer takes a `language` argument. `replace_markdown_fences` and
`render_fence` take the keyword-only `preserve_trailing_blank_lines` option,
which defaults to `False`; only the command pass enables it, so the TOML pass
keeps its established reconstruction.

### Configured non-member manifest rewrites

`lading.config_manifest_rewrites` owns the immutable records and strict schema
for `bump.manifest_rewrites`. `lading.config_validation` provides shared TOML
coercion, mapping-key validation, and selector-segment validation for those
records.

`lading.commands.bump_manifest_rewrite_filesystem` resolves the allowlist
through `lading.utils.confinement`, skips the workspace and member manifests,
and reads each selected manifest's UTF-8 text. It returns
`ManifestRewriteSource` records and performs no TOML rewrite policy.
`lading.commands.bump_manifest_rewrites` plans dependency and string-value
edits from those records without filesystem access.

`lading.commands.bump_manifest_rewrite_strings` compiles configured templates,
protects SemVer prerelease and build-metadata text, detects conflicting
selectors, and applies one-pass selector snapshots. It uses
`bump_toml.select_table` and `bump_toml.value_as_string` and retains each
value's TOML style and trivia.
`lading.commands.bump_manifest_rewrite_dependencies` matches dependency keys
and their `package` aliases in direct, workspace, and target-specific sections.
It replaces the first comparator and keeps later comma-separated comparators
verbatim; `bump_toml` supplies the shared table and dependency vocabulary.
`lading.commands.bump_manifest_rewrite_model` owns the planner's records and
errors.

`lading.commands.bump_prepare_manifest_rewrites.prepare_manifest_rewrites` is
the pipeline adapter. It reads and plans configured sources, confines each
planned destination, and proposes the complete new text on the bump plan as
`WriteCategory.FIXTURE_MANIFEST`. `bump_plan` orders that category after the
workspace and member manifests and before documentation, README, and lockfile
work; fixture-only changes satisfy the manifest-change gate for lockfile
regeneration and are reported in the manifest category. Preparation writes
nothing. `commit_plan` performs the only writes, and a failure part-way leaves
earlier writes in place; the workflow deliberately provides no rollback because
every target and every replacement is validated before the first write.

`lading.commands.bump_manifest_rewrite_bounds` evaluates Cargo comparators
without changing them and reports a rewritten first comparator or retained
later comparator that excludes the target. The dependency planner logs one
warning per affected entry, whether or not the requirement text changes, and
still applies a rewrite that differs, so the operator sees the exclusion and
Cargo's resolver remains the final authority.

`lading.commands.bump_manifest_rewrite_metrics` records bounded planning and
commit outcome counters and durations. Rewrite failures surface as
`ManifestRewriteError`; the CLI reports them as
`Manifest rewrite error: <message>`.

An injected `BumpOptions.workspace` graph is validated before use: its root and
manifest paths must be confined, and each crate name and effective version must
match the member manifest on disk, including `version.workspace = true`
inheritance. A caller that reuses a graph after an earlier bump is therefore
rejected before any fixture text is planned from stale versions.

A live run holds `bump_workspace_write_lock.workspace_write_lock` from planning
through commit and lockfile regeneration; dry runs take no lock. The lock is a
per-workspace advisory lock in a stable per-user state directory derived from
the account's passwd entry rather than `HOME`. A POSIX host must provide a
passwd entry and a writable home for that account, or provision the derived
private account-owned directory. Processes running as another user, editors and
tools that ignore the lock are outside its guarantee. The lock is re-entrant on
the thread that holds it.

#### Documentation fence protection and exclusions

`lading.commands.bump_docs_markers` owns the marker spelling (`NO_BUMP_MARKER`,
`<!-- lading: no-bump -->`), its association rules, and the query that reports
which source lines a reader has acknowledged. `bump_docs_markdown` re-exports
`NO_BUMP_MARKER` so the established import path keeps working, and both the
fence renderer and the previous-version advisory consume `is_fence_protected`.
Do not re-derive the association anywhere else; a second copy would drift from
the rewrite.

A TOML fence is protected when the marker appears in the contiguous run of
comment-only `html_block` tokens directly before it at the fence's own nesting
level. A non-comment HTML block, prose, a heading, another fence, or a
container boundary ends the run; marker text inside a fence body is fence
content. Protected fences are copied from the source text rather than
re-rendered, so indentation, closing marker, and final newline survive. The
documentation pass normalizes line endings to LF before copying, and the
dry-run diff discloses a CRLF or CR normalization; a file with no other change
is not written. The snippet callback is not invoked for a protected fence, and
it cannot set the document-level change flag. Protection is opt-in at the
shared scanner: the TOML pass requests it, while the command pass leaves it off
so a marker does not suppress a Cargo command rewrite.

`exempt_line_numbers` exposes the marker to the advisory. A line is exempt when
it carries the marker, when it directly follows a marker-only line, or when it
lies inside a protected fence. The own-line form matches the documented fence
convention, so a historical paragraph can be acknowledged by putting the marker
on the line above it.

`lading.commands.bump_docs_references` owns the previous-version advisory. Its
`remaining_references` is a pure function of the proposed text and a version
collection: it compiles one whole-token matcher per version, skips exempt
lines, and returns one `LineReference` per matching line and version, sorted.
Matching accepts a `v` or `V` prefix and refuses a longer token, a pre-release
or build-metadata suffix, and a fourth numeric component.
`lading.utils.text.source_lines` supplies the line model, so reported numbers
agree with MarkdownIt token maps; it lives in `utils.text` because the marker
module, the renderer, and the advisory all need it and a module-level import in
`bump_docs_markdown` would cycle.

`lading.commands.bump_docs` owns selection. `prepare_documentation_updates`
expands `bump.documentation.exclude` through the same
`lading.utils.confinement.expand_confined_glob` policy as `globs`. Exclusions
run after the inclusion expansion and before any selected file is read, and
they subtract component sets; an unmatched pattern or a directory-only match
removes nothing. The returned updates are sorted by display path.

#### Documentation dependency identity

`lading.commands.bump_docs_dependencies` owns dependency identity inside TOML
code fences. An entry is identified by its `package` field when that field is
present, and by its key when the field is absent. A present but empty or
non-string `package` field yields no identity, so the entry is skipped rather
than matched on its key. The rule applies at every location the module visits:
the top-level `[dependencies]`, `[dev-dependencies]`, and
`[build-dependencies]` tables, their `[workspace.*]` counterparts, and each
`[target.<spec>.*]` table.

Identity selection lives in this module, not in `bump_toml`. Manifest callers
pass manifest keys (resolved from `cargo metadata` by
`bump_manifests._dependency_sections_for_crate`) to
`bump_toml_dependencies.update_dependency_table`, which stays an exact-key
operation. Keep that boundary: adding `package` matching to the shared helper
would change manifest selection. Dotted dependency entries parse as an
`OutOfOrderTableProxy`; the shared entry dispatch mutates their `version` field
in place, so both manifest and documentation callers can update them once
selection has chosen the key. The user-visible rule is documented in
[the user's guide](users-guide.md) and the implementation notes are in
[the design document](lading-design.md).

### Lockfile regeneration modules

`lading.commands.bump_lockfiles` is the public compatibility façade. It owns
the bump-side `LockfileRepository` port and `CargoLockfileRepository` adapter
and re-exports the public lockfile helpers from cohesive modules.
`CargoLockfileRepository` now carries `trust` and `environ` fields alongside
`runner`: a session-bound adapter receives the trust decision and the
replacement environment, so its override check inspects the approved sources
and its Cargo invocations receive the session environment. `environ` may be set
only with `runner`, because the metadata query receives only the runner and a
split would validate one environment while Cargo ran under another. The
built-in adapter is rebound to the session in `bump_cargo_wiring`, and
`bump_lockfile_config` shares `bump_cargo_config_sources` for source selection
and include traversal. The cohesive modules are:

- `lading.commands.bump_lockfile_manifests` owns
  `merge_discovered_manifests`. It unions configured `bump.lockfile_manifests`
  entries with manifests implied by git-tracked `Cargo.lock` files (reusing
  `lading.commands.lockfile.discover_tracked_lockfiles`); configured entries
  keep their order and discovered entries follow in sorted order.
- `lading.commands.bump_lockfile_paths` owns `LockfileRegenerationError`,
  `resolve_manifest_paths`, and `resolve_lockfile_paths`.
  `resolve_manifest_paths` validates that configured entries stay inside the
  workspace and are named `Cargo.toml`, inserts the workspace-root manifest,
  and de-duplicates resolved paths. `resolve_lockfile_paths` projects that
  execution-ordered manifest tuple to the corresponding `Cargo.lock` paths
  without invoking Cargo.
- `lading.commands.bump_lockfile_planning` owns `LockfilePlan`,
  `CargoBindings`, and `plan_lockfiles`. It validates configured and discovered
  manifests as confined existing targets, asks Cargo with
  `--no-deps --manifest-path` for each manifest's effective workspace root, and
  deduplicates the resulting `Cargo.lock` destinations. It also rejects a
  non-empty `CARGO_RESOLVER_LOCKFILE_PATH`. `CargoBindings` carries the runner,
  environment, and trust decision as one input, because validation and the
  Cargo invocations it guards must observe the same ones.
- `lading.commands.bump_lockfile_regeneration` owns `regenerate_lockfiles`,
  `regenerate_planned`, and their Cargo-execution helpers.
  `regenerate_lockfiles` uses the same validated, root-first manifest order,
  attempts every Cargo update, returns successful lockfile paths in execution
  order, and aggregates multi-manifest failures. `regenerate_planned` performs
  the same attempt-all behaviour over a validated `LockfilePlan` without
  rediscovery.

For screen readers: the following flowchart traces `regenerate_lockfiles`. It
resolves the manifest list, then initializes empty `lockfiles` and `failures`
collections. It loops over every manifest, logging the start and calling
`_run_workspace_lockfile_update`; on success it records the crate's
`Cargo.lock` in `lockfiles`, and on `LockfileRegenerationError` it logs the
exception and appends the manifest and error to `failures`. After the loop, if
there were no failures it logs overall success and returns the regenerated
lockfiles; otherwise it raises — when one manifest was attempted it re-raises
the original cargo error unchanged, and when more than one manifest was
attempted it selects the first failure's cause, builds an aggregated failure
message, and raises `LockfileRegenerationError` chained from that cause.

```mermaid
flowchart TD
    A[Start regenerate_lockfiles] --> B[Resolve manifests]
    B --> C[Init lockfiles and failures]
    C --> D{For each manifest}
    D -->|Next manifest| E[Log regeneration start]
    E --> F[Call _run_workspace_lockfile_update]
    F --> G{LockfileRegenerationError?}
    G -->|No| H[Log success and add Cargo.lock to lockfiles]
    H --> D
    G -->|Yes| I[Log exception and append manifest error to failures]
    I --> D
    D -->|No more manifests| J{Any failures?}
    J -->|No| K[Log overall success and return lockfiles]
    J -->|Yes| P{Single workspace-root manifest?}
    P -->|Yes| Q[Re-raise original cargo error unchanged]
    P -->|No, multiple manifests| L[Select first failure and its cause]
    L --> M[Call _build_aggregate_failure_message]
    M --> N[Raise LockfileRegenerationError with aggregated message chained from cause]
    Q --> O[End]
    N --> O
    K --> O
```

_Figure 1: Control flow of `regenerate_lockfiles` — every manifest is
attempted, and per-manifest failures are collected and reported together after
the loop._

The aggregate branch shown applies when more than one manifest was attempted;
when one manifest was attempted, its lone failure is re-raised as the original
cargo error rather than wrapped in the aggregate message.

`BumpOptions` carries the dependency-injection points used by
`lading.commands.bump.run`. Lockfile operations are reached through the
`lockfile_repository` field, a `bump_lockfiles.LockfileRepository` port
introduced by issue #82: the bump domain never holds a raw command runner. When
the field is `None`, bump uses `bump_lockfiles.CargoLockfileRepository`, the
cargo- and git-backed adapter bound to the default subprocess runner; the CLI
binds the adapter to its selected runner. The adapter merges configured
manifests with manifests discovered from tracked lockfiles, then resolves each
manifest's effective workspace root through Cargo before planning destinations.
In a non-Git workspace, discovery emits a warning and the adapter falls back to
the configured manifests. Tests inject a repository (or bind the adapter to a
recording runner) so lockfile commands can be observed without invoking real
processes. The port's scope is bump-side lockfile planning and regeneration;
publish-side discovery and validation go through the sibling
`lockfile_repository.LockfileInspectionRepository` port (see the Lockfile
helpers section below), so neither the bump nor the publish lockfile domain
holds a raw `CommandRunner` (issue #82).

Bump-time crate-set derivation is centralized in the bump context: the
`excluded` and `updated_crate_names` sets are computed exactly once in
`bump._initialize_bump_context` and threaded to preparation through
`bump_prepare`. Preparation must consume the context sets rather than
re-deriving them per crate, which would make manifest processing quadratic in
workspace size.

Option defaulting is the command layer's responsibility, not the CLI adapter's.
`cli.bump` takes a `BumpFlags` bundle (`dry_run`, `diff`, and
`rebuild_lockfiles`) and forwards each field unchanged; the only resolution of
`rebuild_lockfiles` against `configuration.bump.rebuild_lockfiles` happens in
`bump._initialize_bump_context`. (The Cyclopts TOML loader may hydrate the CLI
flags from `lading.toml` before dispatch, but `cli.bump` itself performs no
coalescing.) Before forwarding, `cli.bump` calls `bump.validate_bump_options`
so the `--diff`/`--dry-run` rule is enforced ahead of workspace discovery.

Bump-time crate-set derivation is centralized in the bump context: the
`excluded` and `updated_crate_names` sets are computed exactly once in
`bump._initialize_bump_context` and threaded to preparation through
`bump_prepare`. Preparation must consume the context sets rather than
re-deriving them per crate, which would make manifest processing quadratic in
workspace size.

`BumpChanges` records the user-visible files touched by a bump run. Its
`lockfiles` field contains the `Cargo.lock` files regenerated after manifest
updates. The output formatter labels these paths as `(lockfile)` so operators
can see which generated files need review and commit.

`BumpChanges.bypassed` is separate from `lockfiles` on purpose. It carries the
git-discovered lockfiles Cargo does not regenerate because their manifest
belongs to another workspace, and the formatter renders each after every
`(lockfile)` line as
`(lockfile, not regenerated: member of the root
workspace; Cargo reads Cargo.lock)`.
The classification lives in `lading/commands/bump_lockfile_bypass.py` and is a
by-product of the Cargo queries `bump_lockfile_planning` already makes;
`LockfilePlan.bypassed` is the only source, so rendering performs no filesystem
or Cargo access. Bypassed entries are body-only and never count as a change
category (issue #451).

`lading.commands.bump_toml_dependencies.DEPENDENCY_SECTIONS` is the canonical
vocabulary of Cargo dependency-section names (`dependencies`,
`dev-dependencies`, and `build-dependencies`). Modules that iterate dependency
sections (`bump_docs_dependencies.update_toml_snippet_dependencies`,
`bump._workspace_dependency_sections`) or map dependency kinds to sections
(`bump._DEPENDENCY_SECTION_BY_KIND`) must derive from this constant rather than
re-declaring the literals, so a change to the recognized section set is made in
exactly one place.

Table location is a separate concern from section naming.
`lading.commands.bump_docs_dependencies` decides which tables the documentation
pass visits — the document root, `[workspace.*]`, and each immediate
`[target.<spec>.*]` — selects each entry by its `package` identity or key, and
delegates the exact-key rewrite to
`bump_toml_dependencies.update_dependency_table`. A module that needs a
different location policy belongs beside it rather than inside the section
vocabulary.

### Model checking the formatting helpers

Three pure helpers in `lading/commands/bump_output.py` carry PEP 316 docstring
contracts (`pre:`/`post:` lines):

- `_build_changes_description` — assembles the Oxford-comma-joined
  category description from a `_ChangeCounts` record. The record holds the four
  category counts, so CrossHair can explore non-empty categories; a
  `BumpChanges` parameter would force it to proxy the nested `Path` values and
  fail.
- `_format_header` — formats the top-level bump result header line.
- `_format_manifest_path` — formats a single manifest path for display
  in the bump output.

Run CrossHair symbolic-execution model checking against the first two helpers
with:

```bash
make crosshair
```

`crosshair-tool` is a dev dependency. `[tool.crosshair]` in `pyproject.toml`
sets per-path and per-condition timeouts to keep the check bounded.
`make crosshair` is **not** part of `make all` or CI; it is an on-demand check
intended for targeted verification when the formatting helpers change.

`_format_manifest_path` keeps its `pre:`/`post:` contract but is intentionally
excluded from the `make crosshair` run. The pinned CrossHair cannot construct a
symbolic `pathlib.Path` proxy — it raises in `intersect_signatures` on CPython
3.14, the project baseline and the version every gateway now uses. Its
behaviour is instead covered by the Hypothesis property test in
`tests/unit/test_bump_output_formatting.py`, which exercises
`_format_result_message` across a wide range of path inputs.

To confirm the model checker reaches a non-empty category rather than only the
zero default, temporarily add `post: False` to `_build_changes_description` and
run `make crosshair`. The reported counterexample should be a `_ChangeCounts`
with at least one positive count (for example, `lockfiles=1`). Restore the
contract afterwards.

## Workspace discovery helpers

### Workspace path normalization (`lading/utils/path.py`)

`normalize_workspace_root(value)` is the shared helper that turns a
user-supplied workspace root into a canonical `Path`. Import it from
`lading.utils`:

```python
from lading.utils import normalize_workspace_root

normalize_workspace_root("~/workspace")  # -> absolute, ~ expanded
normalize_workspace_root(None)  # -> Path.cwd().resolve()
```

It accepts `Path`, `str`, or `None`. `None` selects the resolved current
working directory; any other value is expanded with `Path.expanduser` and
resolved with `Path.resolve(strict=False)`, so `~` is expanded, redundant
separators and `.`/`..` segments collapse, and the result is always absolute.
`strict=False` means a non-existent target is permitted rather than raising.

The implementation is pure `pathlib`
(`Path(value).expanduser().resolve(strict=False)`); it does not round-trip
through any third-party path library. `plumbum` was removed as a dependency in
issue #450, when the last end-to-end helpers migrated to cuprum. Callers across
the codebase rely on this helper for consistent path handling, including
`lading.cli`, `lading.config`, `lading.workspace.metadata.load_cargo_metadata`,
`lading.commands.bump`, and `lading.commands.publish`.

### Lockfile helpers (`lading/commands/lockfile.py`)

`discover_tracked_lockfiles(workspace_root, runner)` filters git-tracked
`Cargo.lock` files outside `target/` with adjacent `Cargo.toml` manifests.
Private helpers `_raise_git_ls_files_failure` and `_lockfiles_with_manifests`
perform the error-handling and path-filtering passes respectively. Discovery
raises `NotAGitRepositoryError` when the workspace is not under git control,
carrying the failing `workspace_root` as a structured attribute; callers that
should skip that condition own the skip policy at their boundary.

Lockfile regeneration after `lading bump` is owned by
`lading.commands.bump_lockfiles.CargoLockfileRepository`. The adapter uses
`bump_lockfiles.merge_discovered_manifests` to union the configured
`bump.lockfile_manifests` entries with manifests implied by
`discover_tracked_lockfiles`, then delegates to `regenerate_lockfiles`, which
runs `cargo update --workspace` per merged manifest. In a non-Git workspace,
discovery emits a warning and the merge uses only the configured entries. The
two cargo strategies differ deliberately: bump refreshes existing pinned
versions in place after manifest rewrites, while publish only probes freshness
read-only via `cargo metadata --locked` and never regenerates.

`validate_lockfile_freshness(manifest_path, runner)` runs
`cargo metadata --locked --manifest-path ... --format-version=1`. It returns a
`LockfileFreshness` result that distinguishes fresh lockfiles, lockfiles that
Cargo says need updating under `--locked`, and unrelated Cargo failures. The
publish pre-flight domain reaches both operations through the
`LockfileInspectionRepository` port (issue #82) rather than holding a command
runner: `_validate_lockfile_freshness` and `_collect_stale_lockfiles` in
`publish_lockfile_preflight.py` depend only on the port, so VCS (git),
filesystem, and cargo execution concerns stay out of the
freshness-classification logic. The port and its git- and cargo-backed adapter,
`CargoLockfileInspectionRepository`, live in
`lading/commands/lockfile_repository.py`; the adapter binds a `CommandRunner`
and the optional pre-flight base environment, applying that environment to any
invocation that does not supply its own.
`publish_preflight._run_preflight_checks` is the composition root: it binds the
adapter to the selected command runner and pre-flight environment. Tests inject
a port double at the `_validate_lockfile_freshness` seam, observing discovery
and validation without invoking real git or cargo. This is the publish-side
counterpart to the bump-side `bump_lockfiles.LockfileRepository`; together the
two ports separate lockfile VCS and filesystem concerns from the command domain
(issue #82).

`_collect_stale_lockfiles` deliberately classifies every tracked lockfile
rather than short-circuiting on the first stale result (issue #83), so the
raised error can list each stale lockfile with its repair command and the
operator repairs the workspace in a single pass.

The release-provenance check (issue #379) follows the same shape, over two
ports. `publish_provenance_port.ReleaseVersionSource` supplies the release
version the workspace declares;
`publish_provenance_manifest.CargoManifestVersionSource` is its adapter, so the
only `read_text` and `tomlkit` use in this feature sits in an adapter module
and the policy receives a version value. `validate_release_version` then
decides whether that text is a release identity.

`publish_provenance_port.ReleaseProvenanceRepository` names the Git evidence —
tag-name validity, whether an exact local tag exists, the head commit, a tag's
commit, a configured-remote check, and a remote tag probe — with
`GitOperationalError` as its failure type. The operations are phrased in the
policy's vocabulary: `git rev-parse` revision syntax and `refs/tags/` prefixes
stay inside `CargoReleaseProvenanceRepository` in
`publish_provenance_repository.py`, the adapter bound to a `CommandRunner`, the
workspace root, and an `os.environ`-based environment. The policy in
`publish_provenance.verify_release_provenance` depends only on the ports, so
the decision about what the evidence means never holds a raw runner or a path
to parse.

Ref lookups are exact: `for-each-ref` and `ls-remote` both match by prefix or
tail, so both outputs are filtered by full ref name, and the remote must be a
configured name because `ls-remote` also accepts a repository path. Records are
split on `\n` rather than `str.splitlines`, which would also split a ref
containing U+2028. `publish_provenance_environment` strips inherited
repository-location variables such as `GIT_DIR`, so an operator's environment
cannot point the evidence at another repository. `publish_provenance_remote`
owns the probe's argv and record parsing.

Only the remote probe gets the non-interactive environment, the
`http.lowSpeedLimit`/`http.lowSpeedTime` stall bound, and the runner's
whole-invocation deadline, because a local `rev-parse` cannot hang. Its SSH
batch mode is applied only when neither `GIT_SSH_COMMAND`, `GIT_SSH`, nor the
repository's `core.sshCommand` is set, so a private remote's identity settings
survive. The probe also passes `controls=CaptureControls(echo_stderr=False)`,
so a diagnostic that may carry credentials is not mirrored before it is
sanitized. Diagnostics are sanitized (stripped of URL userinfo) and bounded in
lines and characters before they reach a log or an exception, because a remote
name may be an alias for a credential-bearing URL.

`LockfileDiscoveryError` inherits `LadingError`; its messages include the git
failure detail.

### `load_cargo_metadata`

Import `lading.workspace.load_cargo_metadata` to execute `cargo metadata` with
the current or explicitly provided workspace root:

```python
from pathlib import Path

from lading.workspace import load_cargo_metadata

metadata = load_cargo_metadata(Path("/path/to/workspace"))
print(metadata["workspace_root"])
```

The helper normalizes the workspace path with `normalize_workspace_root`,
invokes `cargo metadata --format-version 1` through the active `CommandRunner`,
and returns the parsed JSON mapping. Any execution errors or invalid output
raise `CargoMetadataError` with a descriptive message, so callers can present
actionable feedback to users.

Its keyword-only `query` parameter takes a
`lading.workspace.metadata.MetadataQuery(no_deps, manifest_path, locked)`, a
frozen record of the flags one run asks for; `None` asks for the full
dependency graph with no extra flags. `no_deps=True` adds `--no-deps`, so Cargo
reports only the members it can read from the manifests (bump discovery uses it
to stay read-only and cheap). `manifest_path` adds `--manifest-path`, so Cargo
resolves the workspace containing that manifest (lockfile planning uses it).
`locked=True` adds `--locked`: Cargo then refuses to update a stale
`Cargo.lock` and exits non-zero instead, which surfaces as
`CargoMetadataInvocationError`. `MetadataQuery.command()` returns the argument
tuple, for example
`('cargo', 'metadata', '--format-version', '1', '--no-deps', '--locked')`.

### Workspace graph model

`load_workspace` converts the raw metadata into a strongly typed
`WorkspaceGraph` model backed by `msgspec.Struct` definitions. The graph lists
each crate, its manifest path, publication status, and any dependencies on
other workspace members.

```python
from pathlib import Path

from lading.workspace import load_workspace

workspace = load_workspace(Path("/path/to/workspace"))
print([crate.name for crate in workspace.crates])
```

The builder reads each crate manifest with `tomlkit` to detect
`readme.workspace = true` directives while preserving document structure for
future round-tripping.

`load_workspace(workspace_root=None, *, locked=False)` takes a keyword-only
`locked` flag, passed through as `MetadataQuery(locked=locked)`. With
`locked=True` discovery runs `cargo metadata --locked`, so a `Cargo.lock` that
no longer matches the manifests fails discovery with
`CargoMetadataInvocationError` rather than being rewritten. Only
`lading publish --expect-digests` sets it (the command line binds it with
`functools.partial(load_workspace, locked=True)`), because a recorded digest
only means something against a fixed lockfile; every other caller keeps the
default and discovery behaves as before.

## Programmatic publish options

When invoking `lading.commands.publish_staging.staged_workspace`
programmatically, callers can customize behaviour via `PublishOptions`. The
defaults are:

- `allow_dirty=True` — skip the git cleanliness guard. The library default is
  deliberately unchanged: direct callers keep the permissive behaviour they had
  before issue #378. The CLI is stricter, resolving `--live` to
  `allow_dirty=False` and dry runs to `allow_dirty=True`. The guard itself runs
  in `publish.run()`; `staged_workspace` accepts `PublishOptions` but does not
  read `allow_dirty`, so a direct caller of `staged_workspace` receives no
  clean-tree check.
- `live=False` — run `cargo publish --dry-run` rather than uploading crates.
- `build_directory=None` — create a fresh temporary directory for staging.
- `preserve_symlinks=True` — preserve symbolic links in the staged workspace.
- `cleanup=True` — remove the staged copy when publication ends, including
  when it fails or is interrupted. This defaulted to `False` before issue #269,
  so every run leaked a copy of the workspace.
- `sccache_stats=False` — query the sccache binary named by `RUSTC_WRAPPER`
  around every cargo build and log one compiler-cache line per invocation.
- `sccache_stats_json=None` — also write the JSON report to this path
  (relative paths resolve against the workspace root); implies `sccache_stats`.
- `skip_preflight=None` — let `[preflight] skip` decide whether the pre-flight
  runs its auxiliary builds and cargo check/test pair. A caller that has
  already verified the workspace passes a
  `SkipPreflightDecision(skip=True, source=...)`, whose source names the input
  in the publish log and labels the `publish.preflight` metric.
- `expect_digests=None` — a `sha256sum`-format file of expected archive digests
  (`--expect-digests`); a relative path resolves against the workspace root.
  Setting it turns on archive verification, `--locked --registry crates-io` for
  both cargo commands, locked workspace discovery, and the crates.io-only
  restriction (issue #419).
- `cargo_environment=None` — a `CargoEnvironment` (the `CARGO_REGISTRY_DEFAULT`
  value, Cargo's home, and the registry token values to hide) resolved once by
  `lading.cli` so the publish command stays free of ambient state. It is
  required with `expect_digests`, which refuses to run without it.
- `record_digests=None` — a file to write the staged archives' digests to
  (`--record-digests`), instead of publishing. It turns on the same lockfile,
  registry and discovery restrictions as `expect_digests`, needs
  `cargo_environment`, and excludes `live` and `expect_digests` (issue #472).
- `published_digest_fetcher=None` — replaces the crates.io download used to
  compare an already-published version. Tests pass a fake so nothing reaches
  the network.

Additional parameters `configuration`, `workspace`, and `command_runner` allow
dependency injection for testing and are typically left unset.

Examples:

- `PublishOptions(preserve_symlinks=False)` — disable symlink preservation when
  staging the workspace (useful when external assets need to be copied rather
  than linked).
- `PublishOptions(cleanup=False)` — retain the staged copy for inspection
  instead of removing it, and log where it was left. Removing it is then the
  caller's responsibility; `lading publish --keep-staging` sets this.
- `PublishOptions(allow_dirty=False)` — require a clean git working tree before
  proceeding with publish preparation. The CLI resolves this for `--live`
  unless the operator passes `--no-forbid-dirty`.
- `PublishOptions(live=True, allow_dirty=True)` — a direct caller that uploads
  from a dirty tree gets one WARNING from `run()`; the CLI does not add a
  second warning at its own layer.

### Staging exclusions (`stage_exclude`)

`staged_workspace` and `prepare_workspace`, and the internal
`publish_staging_tree.copy_workspace_tree`, each take a keyword-only
`stage_exclude` sequence of workspace-relative path patterns. The parameter is
separate from `PublishOptions` because it comes from configuration
(`PublishConfig.stage_exclude`) rather than from the command line, and
`publish.run` forwards `active_configuration.publish.stage_exclude` on every
call. Both public entry points default to
`lading.config.DEFAULT_STAGE_EXCLUDE`, currently `(".git",)`, so a programmatic
caller gets the same behaviour as the CLI without repeating the default.

The policy is split by what it touches. `lading.stage_exclude_policy` holds the
pure predicates: they accept workspace-relative `PurePosixPath` values and
never read the filesystem or the command layer.
`lading.commands.publish_stage_exclude` is the staging adapter: it inspects the
workspace, walks symbolic links, and keeps the copy/cleanup lifecycle free of
pattern matching.

The pure module owns:

- `match_stage_exclude`, the single predicate every call site uses. A pattern
  without `/` matches a basename at any depth; a leading `**/` is stripped
  first, so `**/venv` also matches a top-level `venv`. A pattern containing `/`
  is matched against the whole `PurePosixPath`, and `fnmatch.fnmatchcase` lets
  its `*` span separators. A leading `**/` lifts that anchoring: the stripped
  remainder also matches below any ancestor, so `**/crates/app/venv` matches
  `tools/crates/app/venv`.
- `exclusion_of`, which applies `match_stage_exclude` to a path and each of its
  ancestors, because excluding a directory removes everything below it.
- `excluded_manifest_message` and `dangling_dependency_message`, which turn an
  exclusion into the operator-facing refusal or `None`. They take the
  manifest's workspace-relative path and, for a link chain, the dependency
  paths the adapter collected.

The adapter owns:

- `_stage_exclude_ignore`, which adapts `match_stage_exclude` to
  `shutil.copytree(ignore=...)`. Returning a directory name prunes it before
  `copytree` descends, so excluding `target/` costs nothing rather than copying
  and discarding it. The callback matches lexically against the root passed to
  `copytree`, because its recursive `src` arguments are that root joined with
  each entry name.
- `_validate_stage_exclude`, called by `_stage` before the temporary directory
  is created or anything is copied. It checks the workspace manifest and every
  planned crate manifest, including crates skipped by `publish = false` or
  `publish.exclude`, and raises `PublishPreparationError` naming both the
  pattern and the manifest it would remove. A member whose manifest resolves
  outside the workspace root is skipped, since staging never copies it. When
  `PublishOptions.preserve_symlinks` is set, a manifest is checked a second
  time through each symbolic link in its path, including a link in a parent
  directory, and through each in-workspace target those links name: every link
  is copied as written, so pruning any of them would leave a dangling staged
  manifest. A directory link carries the rest of the path to its target, so
  `alias -> manifests` makes `alias/alpha/Cargo.toml` depend on
  `manifests/alpha/Cargo.toml`; checking only `manifests` would accept a
  pattern that removes the manifest. A component the link text enters before a
  later `..` counts too, because the kernel must traverse it:
  `../bridge/../manifests/Cargo.toml` needs `bridge` copied even though a
  lexical join names only `manifests/Cargo.toml`. A target outside the
  workspace is not checked, because dereferencing it still finds the original
  file. A link's target is resolved the way the kernel resolves it: the parent
  directory is resolved first, then the link text is joined, so a `..` inside
  the text applies to the physical parent rather than the lexical one. Each
  link in the parent chain is still walked separately, so that resolution loses
  no dependency. A manifest link that names nothing, because its target is
  missing or the chain loops, is treated as absent: there is no target staging
  could have copied. Any other failure to inspect it, such as a permission
  denial, is not turned into absence: the adapter probes links with a no-follow
  `lstat` and `stat.S_ISLNK` instead of `Path.is_symlink`, which reports every
  `OSError` as `False`. A genuinely unreadable workspace therefore raises
  `StageExcludeInspectionError`, a `PublishPreparationError` subclass that
  `_recorded_stage` counts apart from a refused pattern.

Spelling rules are shared by both entry routes. `publish.stage_exclude` can
come from `lading.toml` or from a direct call to the public staging functions,
and neither route may silently accept a pattern that can never match.
`lading.stage_exclude_policy` owns those rules so it depends on neither the
configuration nor the command layer: `normalize_stage_exclude` strips one
trailing slash from each pattern and rejects a bare string, blank,
`!`-prefixed, absolute, backslash-separated, and `.`, `..` or empty-segment
spellings. `lading.config_publish_preflight._stage_exclude` translates its
`StageExcludeError` into `ConfigurationError` for a bad file, and `_stage`
applies it before the temporary directory exists, translating it into
`PublishPreparationError` and logging the normalized tuple.
`match_stage_exclude` therefore only ever sees relative, normalized paths.

`_stage` copies the workspace and returns the result; it records no telemetry.
`_recorded_stage` wraps it, classifies the attempt (`success`, `rejected` for a
refused exclusion or unsafe staging path, `inspection_failed` for an unreadable
workspace, `failed` for a copy error), and hands the outcome and elapsed time
to a `StageRecorder`. A refused configuration raises
`StagingConfigurationRefusedError`, a `PublishPreparationError` subclass, so a
copy failure wrapped as `PublishPreparationError` is not mistaken for a bad
configuration. `staged_workspace` and `prepare_workspace` take a keyword-only
`telemetry` argument, a `StagingTelemetry` value object from
`lading.commands.publish_staging_telemetry` holding the clock and recorder,
defaulting to `time.perf_counter` and the process metric summary. A caller can
therefore supply a deterministic duration or observe staging without reading
the global registry. The wrapper is the only place that decides an outcome, so
the copy and the metrics cannot disagree about what happened. Telemetry is
best-effort: a clock or recorder failure is logged and ignored, because it must
never fail a staging or replace a staging error.

The symbolic-link walk stays in `publish_stage_exclude.py` beside the copy
callback and the pre-copy check rather than moving to its own module. It has
one consumer, and its output is only meaningful to the manifest invariant that
module owns; extracting it would create a one-caller adapter and separate the
walk from the check that interprets it. A second consumer would be the point to
split it.

`publish_staging_tree.begin_staging` calls
`warn_if_live_publish_loses_git_selection` before copying. It logs a `WARNING`
when `PublishOptions.live` is set and the effective patterns match `.git`,
because Cargo then selects package files without a checkout: `.gitignore` no
longer applies, and a live upload cannot be undone. The warning exists for the
default `(".git",)` case, so removing the default from `DEFAULT_STAGE_EXCLUDE`
must revisit it rather than leave a message that never fires.

When adding a pattern spelling, change `lading.stage_exclude_policy` if the
spelling must be accepted or rejected, and change `match_stage_exclude` if it
must match differently. Cover the copy filter in
`tests/unit/test_publish_staging_exclusions.py`, and the staging boundary,
default exclusion and live-publish warning in
`tests/unit/test_publish_staging_boundary.py`. Cover the pure policy and the
staging boundary in `tests/unit/test_publish_stage_exclude_validation.py`,
symbolic-link traversal in `tests/unit/test_publish_stage_exclude_links.py`,
and inspection failures in
`tests/unit/test_publish_stage_exclude_inspection.py`. `match_stage_exclude` is
the only predicate that decides matching, so the validator and the copy cannot
diverge.

## Publish command internals

`PublishOptions.allow_unpublished_workspace_deps` is a dry-run-only override
for release trains where one workspace crate depends on another crate version
that is part of the same publish plan but is not visible in the crates.io index
yet. When enabled, `lading publish` downgrades that specific index-lookup
failure to a warning and continues. The option is rejected at runtime when
`live=True`, so it cannot mask a real upload failure.

The CLI accepts `--allow-unpublished-workspace-deps`,
`--no-allow-unpublished-workspace-deps`, or an omitted value. The helper
`lading.cli._resolve_allow_unpublished_workspace_deps()` resolves that
tri-state command-line surface to the concrete boolean stored on
`PublishOptions`: omitted dry-run invocations resolve to `True`, omitted live
invocations resolve to `False`, and explicit values are honoured. This keeps
the command dataclass free of adapter-only state while preserving the dry-run
default expected by operators.

### Live publish credential subsystem

`lading publish --live` resolves registry credentials before the pre-flight.
The subsystem is a pure query plus one reporting boundary, split so each module
has one owner:

| Module                       | Responsibility                                                                                             |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `publish_cargo_home`         | Resolve `CARGO_HOME` against a base directory.                                                             |
| `publish_cargo_files`        | Discover the `.cargo/config` and credentials files Cargo would read.                                       |
| `publish_cargo_parse`        | Parse one file into credential-relevant settings; token values are discarded here.                         |
| `publish_cargo_model`        | The parsed layer and credentials-file value types.                                                         |
| `publish_cargo_config`       | Merge layers in Cargo's precedence order and expose the merged configuration.                              |
| `publish_cargo_providers`    | Provider precedence, alias resolution, environment-variable names, and index-URL registry-name resolution. |
| `publish_cargo_tokens`       | Token-presence queries over the environment, layers, and credentials file.                                 |
| `publish_credential_targets` | Choose each publishable crate's target registry and the configuration view it came from.                   |
| `publish_credential_sources` | Walk the token sources in Cargo's order and report the winner or the uncertainty.                          |
| `publish_credential_checks`  | Turn one registry's source scan into an outcome.                                                           |
| `publish_credential_model`   | The closed enums and frozen result types.                                                                  |
| `publish_credentials`        | The public query and orchestration boundary; merges per-crate results by registry.                         |
| `publish_credential_report`  | Log lines, the metric, the failure text, and the late hint.                                                |

The dependency direction is one way: `publish_cargo_home`,
`publish_cargo_files`, and `publish_cargo_parse` feed `publish_cargo_config` and
`publish_cargo_providers`; those feed `publish_credential_sources` and
`publish_credential_checks`; `publish_credentials` composes them and
`publish_credential_report` renders the result. `publish_credential_report` is
the only module that logs or increments a counter.

The public entry points are `check_publish_credentials` (the pure query),
`ensure_publish_credentials` (applies reporting and raises
`PublishCredentialsError`), `CredentialCheckOptions` (the environment and
staging context), and `resolve_cargo_home`. Only the query path is pure;
callers that need the side effects must call `ensure_publish_credentials`.

Parsed layers and file reads retain token presence only. No type in the
subsystem stores a token value, and no identifier or metric label includes one.

`lading/workspace/publish_setting.py` interprets `package.publish`, and
`WorkspaceCrate.publish_registries` carries the named registries, so the check
derives target registries without re-reading manifests.

Tests use `tests/unit/publish/credential_test_helpers.py`, which bounds
configuration discovery at the temporary directory and supplies an isolated
`CARGO_HOME`, and the autouse `isolate_cargo_credentials` fixture in
`tests/unit/publish/conftest.py`, which strips inherited registry variables.
See the [design document](lading-design.md) and
[ADR-0013](adrs/adr-0013-check-live-publish-registry-credentials.md).

### CLI context loading (`_run_with_context`)

```python
_run_with_context(
    workspace_root: Path,
    runner: Callable[[Path, LadingConfig, WorkspaceGraph, CommandRunner], str],
    *,
    workspace_loader: WorkspaceLoader | None = None,
    checked: CheckedPublishContext | None = None,
) -> str
```

`bump` and `publish` use `_run_with_context` to load configuration and a
workspace graph before invoking the command body. `_command_configuration`
reuses the active configuration or loads it from the workspace and installs a
fresh configuration scope. `_select_runner` chooses the ordinary subprocess
runner or the checked runner with the credential scope.

`bump` supplies the confined, read-only workspace loader. Ordinary publication
uses `load_workspace`. With `checked` set, the default loader runs
`cargo metadata --locked` using the checked runner and redacts its diagnostics.
The context installs the runner with `metadata_module.use_command_runner`,
loads the workspace graph, and passes both to the command body.

### Exception hierarchy (`lading.exceptions`)

`lading.exceptions.LadingError` is the package-level base class for domain
failures raised by lading itself. It extends `Exception` directly and gives
callers one stable type to catch when they want to handle expected lading
failures without also catching unrelated runtime errors from Python, Cargo, git
wrappers, or test doubles.

Every root domain exception should inherit from `LadingError`. More specific
exceptions should continue to inherit from the local root for their feature
area so existing handling remains precise:

| Root exception              | Module                             | Notes                                                                                           |
| --------------------------- | ---------------------------------- | ----------------------------------------------------------------------------------------------- |
| `ConfigurationError`        | `lading.exceptions`                | Base for configuration loading and validation failures; `lading.config` re-exports it.          |
| `WorkspaceModelError`       | `lading.workspace.models`          | Base for workspace graph/model validation failures.                                             |
| `CargoMetadataError`        | `lading.workspace.metadata`        | Base for cargo metadata execution and parsing failures.                                         |
| `CommandSpawnError`         | `lading.runtime.command_errors`    | Raised when the command runner cannot spawn an external command.                                |
| `CommandPreparationError`   | `lading.runtime.command_errors`    | Raised when a catalogue, scope, resolver, or binding rejects a command before it spawns.        |
| `LockfileDiscoveryError`    | `lading.commands.lockfile`         | Raised when git cannot list tracked lockfiles.                                                  |
| `LockfileRegenerationError` | `lading.commands.bump_lockfiles`   | Raised when configured bump lockfile manifests are invalid or `cargo update --workspace` fails. |
| `PublishPlanError`          | `lading.commands.publish_plan`     | Raised when a publish plan cannot be constructed.                                               |
| `ReadmeTranspositionError`  | `lading.commands.bump_readme`      | Raised when the workspace README cannot be transposed into a crate during `lading bump`.        |
| `PublishPreparationError`   | `lading.commands.publish_manifest` | Raised when staged publish manifests or workspace assets cannot be prepared.                    |
| `PublishPreflightError`     | `lading.commands.publish_errors`   | Raised for local publish validation and pre-flight failures.                                    |

Domain ownership: README transposition failures during `lading bump` are owned
by the bump domain (`ReadmeTranspositionError`); publish staging failures are
owned by the publish domain (`PublishPreparationError`). Bump modules must not
import publish-domain error types for unrelated conditions, and vice versa.

Reuse plan:

- New command, workspace, and configuration modules should define exactly one
  local root exception that subclasses `LadingError` when they introduce a new
  failure family.
- Subclasses should inherit from that local root, not from `LadingError`
  directly, unless they are themselves the root of a new family.
- Do not inherit lading domain exceptions from `RuntimeError`; reserve
  `RuntimeError` for unexpected programming errors or third-party APIs that
  already expose it.
- Keep messages useful at the boundary where they are raised. Include the
  relevant path, crate name, command, or configuration key so CLI handlers can
  report the exception without reconstructing context.

Usage guidance:

- CLI and integration boundaries may catch `LadingError` to render expected
  lading failures as user-facing diagnostics.
- Feature code should catch the narrowest local exception it can handle, such
  as `PublishPreflightError` or `LockfileRegenerationError`, and let unrelated
  `LadingError` subclasses propagate.
- Tests should assert the specific exception type for the behaviour under test,
  then use `LadingError` only when verifying common boundary handling.

`lading.commands.publish_errors` defines the public error boundary for publish
orchestration. Both publish exceptions inherit from the package-level
`LadingError` base and carry their message through the standard `args` tuple.

| Exception               | Raised when                                                                                                                                                                                                                                    |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `PublishPreflightError` | A local check fails before publication begins — dirty working tree, auxiliary build failure, failed `cargo check`/`cargo test` preflight, or an invalid option combination (e.g. `--live` combined with `--allow-unpublished-workspace-deps`). |
| `PublishError`          | A `cargo publish` invocation fails after pre-flight checks have passed. Subclasses `PublishPreflightError`.                                                                                                                                    |

Callers of `lading.commands.publish.run` may catch `PublishPreflightError` to
handle both validation and publish-phase failures through one `except` clause,
or catch `PublishError` first when publish-phase failures require distinct
handling.

### Internal APIs carry no compatibility aliases

Private (underscore-prefixed) functions and modules carry no stability contract:
`lading`'s own application code is the only consumer of its internals. When a
helper moves to a new canonical module, update every call site and test patch
target in the same change — do not leave a module-level alias or thin wrapper
behind to keep old `monkeypatch.setattr` targets resolving. Tests must patch or
invoke the module that defines the helper (for example,
`publish_preflight._run_preflight_checks` rather than a re-export on
`publish`). If an internal seam churns often enough that many call sites keep
breaking, introduce an explicit port (a protocol the call sites depend on, as
with `CommandRunner` in `lading.runtime`) rather than accreting ad hoc
backwards-compatibility shims.

This rule applies to private, underscore-prefixed symbols only. A public
exception type raised by a still-public entry point must remain re-exported on
the module that exposes that entry point: for example, `publish` re-exports
`PublishPlanError as PublishPlanError` so that callers catching
`except publish.PublishPlanError` after a call to `publish.plan_publication()`
continue to work.

#### Shim inventory

The issue #163 sweep removed the following shims; each row records the
canonical replacement callers and tests now use directly:

_Table 1: Compatibility shims removed by the issue `#163` sweep and their
canonical replacements._

| Removed shim                                                                                                                                                                                                                                                                                                                                                          | Location                            | Canonical replacement                                                                                                                                                                                    |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Eleven `publish_preflight` private aliases (`_preflight_argument_sets`, `_CargoPreflightOptions`, `_apply_compiletest_externs`, `_build_preflight_environment`, `_build_test_arguments`, `_compose_preflight_arguments`, `_normalize_test_excludes`, `_run_aux_build_commands`, `_run_cargo_preflight`, `_validate_lockfile_freshness`, `_verify_clean_working_tree`) | `publish.py`                        | `lading.commands.publish_preflight` (patch/call the defining module directly)                                                                                                                            |
| `_validate_lockfile_freshness` re-export                                                                                                                                                                                                                                                                                                                              | `publish.py`                        | `lading.commands.publish_lockfile_preflight` (patch/call the defining module directly)                                                                                                                   |
| `_run_preflight_checks` thin wrapper                                                                                                                                                                                                                                                                                                                                  | `publish.py`                        | `publish_preflight._run_preflight_checks` (called directly by `run()`)                                                                                                                                   |
| Re-exports `_append_section`, `_format_plan`                                                                                                                                                                                                                                                                                                                          | `publish.py`                        | `publish_plan.append_section`, `publish_plan.format_plan`                                                                                                                                                |
| Re-export `metadata_module`                                                                                                                                                                                                                                                                                                                                           | `publish.py`                        | `lading.workspace.metadata`                                                                                                                                                                              |
| Re-export `StripPatchesSetting`                                                                                                                                                                                                                                                                                                                                       | `publish.py`                        | `lading.config.StripPatchesSetting`                                                                                                                                                                      |
| Six `bump_toml` re-exports (`_parse_manifest`, `_select_table`, `_assign_version`, `_value_matches`, `_update_dependency_sections`, `_update_dependency_table`)                                                                                                                                                                                                       | `bump.py`, then `bump_manifests.py` | `lading.commands.bump_toml` (`parse_manifest`, `select_table`, `assign_version`, `value_matches`) and `lading.commands.bump_toml_dependencies` (`update_dependency_sections`, `update_dependency_table`) |
| `_log = LOGGER` alias                                                                                                                                                                                                                                                                                                                                                 | `bump.py`                           | the module-level `LOGGER`                                                                                                                                                                                |
| Private `_append_section` / `_format_plan`                                                                                                                                                                                                                                                                                                                            | `publish_plan.py`                   | renamed to public `append_section` / `format_plan`                                                                                                                                                       |
| `split_command` / `_split_command` wrapper                                                                                                                                                                                                                                                                                                                            | `publish_execution.py`              | `lading.runtime.subprocess_runner.split_command`                                                                                                                                                         |

#### Retained boundaries

Not every module-level indirection is a compatibility shim. The following
boundaries were deliberately kept because they serve a purpose beyond masking a
rename:

- `publish_execution.invoke` is the default `CommandRunner` for ordinary
  publication. Tests stub it to intercept subprocess execution.
  `publish_execution.command_runner` chooses an injected runner,
  `redacting_invoke` for checked publication, or `invoke` for the ordinary path.
- `publish.PublishPlanError` (re-exported as
  `PublishPlanError as PublishPlanError`) — a public exception raised by the
  still-public `publish.plan_publication()`; retained so
  `except publish.PublishPlanError` keeps working. It is a public-API boundary,
  not a private shim.
- The `CommandRunner` protocol in `lading.runtime` — the stable port for
  execution concerns; the sanctioned alternative to ad hoc shims when a seam
  churns.

### Extracted publish modules

`publish_plan.py` owns publication planning and plan rendering. Its
`PublishPlan` dataclass is the immutable boundary between workspace analysis
and execution: it stores the workspace root, publishable crates in the resolved
order, crates skipped by manifest/configuration, and configured exclusions that
did not match a workspace crate. `plan_publication()` builds that object by
filtering non-publishable crates, applying `publish.exclude`, validating
`publish.order` when present, or deriving a deterministic dependency order.

`publish_plan.py` also owns section rendering for plan output.
`render_section(items, *, header, formatter=str, empty_message=None) ->
list[str]`
is the single section renderer (issue #107): a query that returns the
formatted lines rather than mutating an accumulator. Non-empty items render
`[header, "- <formatter(item)>", ...]`; an empty sequence renders `[]` (the
section is omitted) unless `empty_message` is supplied, in which case it renders
`[empty_message]`.
`append_section(lines, items, *, header, formatter=str) -> None` is a thin,
backwards-compatible command wrapper that delegates to `render_section` and
extends `lines` in place; it has no `empty_message` parameter and is retained
as the historical public helper, though new code may prefer `render_section`.
`format_plan(plan, *, strip_patches) -> str` composes the `lading publish` plan
summary by calling `render_section` for the publishable crates (with
`empty_message="Crates to publish: none"`) and for each skipped-crate group,
then joins the resulting lines. All three helpers are public exports of
`publish_plan`.

`publish_staging.py` is the public staging surface: the two entry points,
exclusion validation before any directory exists, the `_stage` copy
orchestration and the `_recorded_stage` classifier. Its collaborators are split
by responsibility. `publish_staging_tree.py` owns the build directory, the
`copytree` call, the live-publish `git` warning and the path arithmetic into
the copy. `publish_staging_cleanup.py` owns tree removal, the tracked-root set
and the `SIGTERM` handler. `publish_staging_types.py` owns the return types and
their summary formatting; the names stay importable from `publish_staging`.
`publish_staging_errors.py` owns the configuration-refusal marker.
`publish_staging_telemetry.py` owns the recorder protocol, the production
metric recorder, the telemetry value object, and the helpers that keep a
failing clock or recorder from disturbing a publish. The exclusion adapter — the
`copytree` ignore callback, the symbolic-link walk, and the pre-copy manifest
check — lives in `publish_stage_exclude.py` (issue #262) so the copy and
cleanup lifecycle does not also own exclusion semantics. The pure decisions
those checks rest on, including pattern matching and the spelling rules, live
one layer lower in `lading.stage_exclude_policy`, which accepts
workspace-relative values and depends on neither the filesystem nor the command
layer. `publish_manifest.py` owns the `publish.strip_patches` staging-time
manifest mutation, and `publish_staged_readme.py` points each adopting crate's
staged manifest at the README it adopted, reusing the manifest reader and
writer in `publish_manifest`. Only `publish_staged_dispatch.py` calls it, on a
staged copy, after patch stripping. These operations run before any
`cargo package` or `cargo publish` command, so the command runner works against
a prepared snapshot rather than the source workspace. Workspace README adoption
is not performed here; the `lading bump` command transposes the workspace
README into each opted-in crate before publication, and publish staging never
creates or rewrites a README file.

`publish_diagnostics.py` owns compiletest failure enrichment. When a cargo
pre-flight test failure mentions compiletest-style `*.stderr` artefacts, the
diagnostic helper locates the referenced files, tails a bounded number of
lines, and appends those snippets to the `PublishPreflightError` message. The
module is deliberately read-only: missing artefacts or unreadable files produce
diagnostic notes rather than replacing the original cargo failure.

`cargo_output_adapter.py` owns parsing raw cargo subprocess output into
structured command failures. `CargoIndexLookupFailure` is the value object for
crates.io index lookup failures, and `parse_index_lookup_failure()` is the
primary owner of cargo's marker-based index-miss detection.

`cargo_registry_output.py` is the display-only counterpart. Its
`extract_published_registry()` reads Cargo's own `Published … at registry …` or
`Uploaded … to registry …` status line for the current crate and version,
strips forced-colour ANSI escapes, and returns a registry only when the
evidence is unambiguous. A missing, mismatched, or conflicting line returns
`None`; publication behaviour never depends on the result.

`publish_failures.py` owns the classification of a failed `cargo package` or
`cargo publish` (`_handle_package_failure`, `_handle_publish_failure`, and the
`_handle_index_missing_version` wrapper that picks the phase's error class), so
`publish_pipeline.py` keeps only the sequencing.

`publish_cargo_phase.py` is the seam shared by the two callers that run Cargo
inside a publish: `publish_pipeline` and `publish_digest_record`. It owns
`cargo_flags()`, `run_recorded_cargo()` (the timed call, reported to the
sccache session, with its `CargoContext`), `begin_phase()`, `record_phase()` and
`sccache_session()` (which begins the session and finishes it however the run
ends). Each takes only what it uses, so a caller needs no pipeline state. Code
that chooses which crates to package or publish stays with its caller.

`publish_index_check.py` owns crates.io index-lookup downgrade decisions after
output has crossed that adapter boundary. It receives `CargoIndexLookupFailure`
instances, applies crate-name canonicalization, and decides whether an index
miss is out-of-plan and fatal, in-plan but still fatal, or in-plan and
downgraded by `allow_unpublished_workspace_deps` during dry-run publication.

`publish.py` coordinates a run. `publish_release_gate.py` holds a live publish
to its release provenance, `publish_staged_dispatch.py` stages a prepared
publication and dispatches it, and `publish_run_state.py` holds what those
stages share. Their entry points are:

- `publish_release_gate`: `verify_provenance` (taking a `ProvenanceRequest`
  and returning `ProvenanceEvidence`), `verify_crate_versions` and
  `confirm_verified_head`.
- `publish_run_state`: the `PublicationRun` and `PreparedPublication` records,
  and the `check_working_tree` guard.
- `publish_staged_dispatch`: `stage_and_dispatch`.

`publish_digests.py`, `publish_archive_check.py`, `publish_archive_outcomes.py`
and the `publish_registry` modules implement `--expect-digests` (issue
[#419](https://github.com/leynos/lading/issues/419); [ADR-016](adrs/adr-0016-verify-archives-against-expected-digests.md)).
`publish_digests` parses supplied text, validates it against the plan and
refuses crates limited to another registry. `publish_digest_files` reads
expectations and hashes local archives in bounded chunks. The verifier is
deliberately narrow and everything it needs is injected:

- `publish_archive_check.ArchiveVerifier` computes and compares digests and
  records outcomes. `publish_digest_run` selects the registry adapter and
  `create_verifier` binds it with the archive reader and outcome observer.
  Before packaging, `settle_published` calls the injected registry adapter,
  compares the result and records the outcome. Packaging precedes publishing
  for each crate in both pipeline modes. Its explicit decision tells the
  publish step whether to skip. Before each Cargo command, `snapshot_archive`
  returns the expected output's file identity and change times. The pipeline
  records an unavailable outcome if inspection fails. `check_archive` refuses a
  pre-existing archive Cargo left alone. It compares the fresh output with
  `PACKAGED` after `cargo package`, with `DRY_RUN_PUBLISH` after
  `cargo publish --dry-run`, and with `UPLOADED` after a live publish. The
  pipeline calls `mark_unverified` when a failed Cargo step is downgraded to a
  warning and `confirm_already_published` compares a version Cargo reports as
  taken.
- `publish_target_dir.private_output` creates a run-owned directory beside the
  staged workspace. The pipeline passes it to both Cargo commands as
  `--target-dir` and `--config build.build-dir=…`. The build path is relative
  to the crate so literal braces in the staging parent bypass Cargo's template
  expansion. This keeps a concurrent Cargo command's output in a shared
  directory out of the verification. Packaging exposes a copy under `package`.
  Modern Cargo publishes the file under `package/tmp-crate`, and earlier Cargo
  used `package`. The publish check accepts exactly one new or changed
  candidate. Archive hashing and file-stamp inspection are injected into the
  verifier.
- `publish_archive_policy` returns decisions from the local and published
  digests, the phase and any earlier unverified outcome. The verifier records
  the decision and raises any error carried by it.
  `publish_archive_outcomes.ArchiveRecorder` stores outcomes and notifies its
  injected observer. `LoggingObserver` owns the log line and the
  `publish.archive_check` counter.
- Rendering for the publish summary is presentation:
  `publish_digest_report.archive_summary`.
- `publish_metrics` holds Cargo duration and dependency downgrade labels in a
  checked run until dispatch and staging cleanup finish. It then masks them
  using the final secret set before recording them in the shared metrics
  registry. A later command can discover a value that matches an earlier
  observation's crate label. Ordinary runs record these metrics immediately.

`PublicationPlanning.discover_workspace()` uses the configured runner, requests
locked metadata for checked publication and redacts any diagnostics. A missing
workspace root becomes `WorkspaceModelError`. Once the coordinator has a graph,
`PublicationPlanning.plan_from(graph)` derives a publish plan without
discovery. A checked live run passes the initial graph to both digest
validation and the credential gate. It discovers a fresh graph after pre-flight
and rechecks the plan against the existing expectations.

`publish_digest_record.package_and_record` implements `--record-digests` (issue
[#472](https://github.com/leynos/lading/issues/472); [ADR-021](adrs/adr-0021-record-digests-through-publish-staging.md)).
The coordinator calls `publish_digest_record.dispatch`, which runs it in place
of `publish_pipeline.dispatch_publication`, after the same pre-flight, staging
and manifest rewrites. Any step that changes what `cargo package` reads must
therefore run before that branch, so recording and checking cannot drift apart.
`publish_cargo_phase.run_workspace_package()` builds the flags with
`cargo_flags()` and times the call with `run_recorded_cargo()`. The recorder
packages all publishable crates in that one invocation, hashes them from the
private output and writes the file through
`publish_digest_files.write_digests`, the only writer of that format beside
`publish_digests.format_digest_text`. It returns a `RecordedDigests` value,
which `publish_digest_report.recorded_summary()` renders when
`render_summary()` receives it as `recorded=`. `PublishOptions.digest_path` is
the single test for "this run records or checks digests"; use it for anything
both kinds of run need, such as `--locked` and token redaction.

`publish_execution` selects runners for Cargo invocations and workspace
discovery. `publish_digest_run.begin_digest_run` reads expectations before
discovery for the initial check, then passes the concrete plan to
`publish_digest_run.check_and_create_verifier`. `publish_digest_registry`
checks the checkout and staged registry defaults.
`publish_digest_config.CargoEnvironment` carries the caller-resolved default,
Cargo home and known values. `effective_default_registry` selects the effective
default and `refuse_alternate_default_at` refuses every non-empty registry
other than crates.io.

`publish_digest_run.check_recording_plan` applies the registry checks to a
recording run, `recheck_digest_run` repeats them on the graph found after the
pre-flight, and `refuse_staged_defaults` repeats the default-registry check
from the staged paths. `require_crates_io_crates` formats the refusal for the
crates that `publish_digests.crates_limited_elsewhere()` returns. These guards,
and those in `publish_digest_registry` and `publish_digest_config`, take a
`publish_digest_mode.DigestMode` as `mode=`, which also holds the option
spelling their messages show. The registry adapter supplies the paths and
configuration values for both checkout and staged workspaces.
`publish_cargo_config_files` supplies lazy filesystem reads. The registry
policy checks `CARGO_REGISTRY_DEFAULT`, then configuration files from the
invocation directory through its ancestors, then Cargo home. Where a directory
has both Cargo configuration files, the extensionless one wins.

`lading.cli_environment.read_cargo_environment` returns the Cargo environment
and credential-file failures. `lading.cli_redaction.protected_environment`
protects diagnostics before that read, adds the collected secrets to the open
scope and reports any failures with that scope. It gives `_select_runner` the
scope for workspace discovery. `publish.run` opens an explicit child scope for
checked publication. Its runners use that scope for Cargo output and
diagnostics. An ordinary run uses the plain subprocess runner.

The entry point's file is only the first: a relative `CARGO_HOME` is resolved
by Cargo against each command's working directory, so before starting each
command `redacting_runner` reads the credentials file of the home that command
runs with using non-empty `CARGO_HOME`, Unix `HOME`, or Windows `USERPROFILE`.
Relative paths resolve from the command's working directory. Stable checked
publishing requires Cargo 1.90 or later for `cargo package --registry`. On
Unix, Cargo 1.90 and newer in the tested range use the account home when `HOME`
is empty. Cargo 1.88 and 1.89 used `.cargo` in the working directory. For an
explicitly empty `HOME` and absent or empty `CARGO_HOME`, lading inspects both
locations for credentials, including when the command inherits that
environment. The runner adds file and environment token values to its scope
before entering the subprocess adapter. Windows token variable names are
matched case-insensitively. A runner changes only the scope it is handed, never
an enclosing one; when a `use_secrets` block ends, its values are handed to the
supplied parent (`SecretScope.parent`), so a learned token stays hidden until
the outermost scope ends. A scope's `secrets` are its own values plus every
enclosing scope's, read live, so a child sees what its parent learns later. The
relative home is never made absolute once for the whole run. `redact_text`
replaces, left to right, the longest secret starting at each position, so the
result does not depend on the order secrets are given in. Every known secret is
replaced, including one that could overlap the `<redacted>` marker, as a
named-registry token that is just `redacted` could: `marker_for` then builds
the marker from one character found in no secret (framed by `<` and `>` when no
secret has a bracket), so no secret can show through it, and fails closed with
`ValueError` if none is left. The marker depends only on the set of secrets, so
`SecretRedactor` reproduces it exactly for any chunking by keeping the tail raw
until later input settles it (a Hypothesis property checks the equivalence).
The runner captures each stream raw and filters only the mirrored text
(`EchoFacade` over `stream_relay.write_to_relay_sink`, with the redactor's tail
flushed at stream close). Messages built from captured output use the live
secret scope before any trimming or truncation. `command_detail` and
`append_detail` still redact only the `secrets` passed explicitly. Diagnostics
that also classify Cargo or Git failures inspect the raw capture for
classification and redact the detail they show. The spawn error, the logged
command line and the debug environment log redact by value too. `use_secrets`
sanitizes an exception leaving its scope. It cleans the exception's arguments,
nested attributes and chain in place where possible. It raises a redacted
replacement with its implicit context cleared when the type cannot be sanitized
in place.

The CLI and checked publication entry points explicitly activate
`protect_process_logging` beside their secret scopes. The hooks protect records
at creation, cover `Logger.makeRecord` extra fields and filter root handlers.
Their process-wide lifetime matches the protected call. Open logging boundaries
share the combined values so overlapping secrets are redacted whole. The CLI
protects credential-file discovery and passes its scope's redactor to stderr,
command summaries and the Cyclopts formatter. Every runner logs through
`subprocess_runner.run_logged`, so the `Running external command` line is
identical with or without redaction; `process_env` logs only the names of
environment overrides, never their values. `publish_registry` is the injectable
`PublishedDigestFetcher` port. `publish_registry_url` validates the archive
identity and builds the static host URL. `publish_registry_transport` hashes
one bounded response, checking `Content-Length`. `publish_registry_reads` owns
the shared 180 s deadline and caps each read. The side-effect-free
`publish_registry_retry` policy decides when to retry a transient response,
including a short body or `IncompleteRead`. `publish_digest_run` passes a
telemetry observer to the production fetcher and supplies its counter sink. A
caller that omits the observer still performs the download and bounded retries.
`publish_registry_telemetry.FetchTelemetry` counts each attempt under
`publish.archive_fetch`, logs each retry with its attempt number, elapsed
milliseconds and remaining budget, and logs one bounded summary (attempts,
elapsed milliseconds and `failure_category`) before a lookup gives up. Each
underlying socket read is bounded by a socket timeout of the 60 s request
timeout or the budget left, whichever is less, so a stalled body costs one
request timeout and is retried while budget remains, reading with `read1`; that
does not bound one `read1` call, since CPython's chunked reader can make
several reads in one while it consumes the trailers, nor closing. The budget is
therefore not a strict bound on elapsed time: deadline checks once the body is
read and the response closed, before a digest or a 404's `None` is returned,
reject a result that arrives after expiry, so expiry is never reported as
either, but they cannot interrupt a `read1` or a close already in progress. The
new errors (`ExpectedDigestsError`, `ArchiveMismatchError`,
`UploadedArchiveMismatchError`, `PublishedArchiveConflictError`) live in
`publish_errors`, as do `ArchiveUnavailableError` and
`PublishedArchiveUnavailableError`.
`tests/e2e/test_publish_expect_digests_cli.py` covers the option through the
real `lading` process, with a stub `cargo` (`tests/e2e/helpers/stub_cargo.py`)
on `PATH` and a loopback server standing in for the archive host (the process
is started through a launcher that points the downloader at it, so nothing
reaches crates.io). `tests/helpers/publish_digests.py` provides `FakeCargo`,
`FakeRegistry`, and `PublishRig`, which drive `publish.run` in process without
a subprocess or socket; the behavioural scenarios in
`tests/bdd/features/publish_expect_digests.feature` use them because a download
cannot be injected into the CLI subprocess the other publish scenarios run.
`tests/helpers/cargo_workspace.py` builds real Cargo and Git workspaces for the
staged-README and record-digests scenarios; `warm_cargo_home()` there pays
Cargo's first-use cost before any timed test.

`publish_sccache_stats.py`, `publish_sccache_report.py`, and
`publish_sccache.py` implement the opt-in compiler-cache instrumentation (issue
[#252](https://github.com/leynos/lading/issues/252)).
The `_stats` module is the adapter: `detect_wrapper()` recognizes an sccache
binary named by `RUSTC_WRAPPER`, `query_snapshot()` and `query_text()` run its
`--show-stats` forms through the `CommandRunner` port with `echo_stdout=False`,
and `parse_counters()` reduces the JSON payload to `SccacheCounters` (requests,
hits, misses, errors). `publish_sccache_report.py` owns `SccacheLedger`, the
pure reducer (baseline, previous snapshot, records, `attribute()`, `delta`,
`report()`), and the report formatting and atomic-serialization helpers.
`publish_sccache.py` owns `SccacheSession`, which sequences the side effects
around that bookkeeping: `dispatch_publication` enters
`publish_cargo_phase.sccache_session()`, which creates the session after
pre-flight (a report path alone opts in), `begin()`s it before the first cargo
build, `record()`s after every per-crate cargo invocation (one snapshot, one
ledger entry, one log line), and `finish()`es in a `finally` with the pipeline
delta, the human-readable mirror, and the optional atomically written JSON
report. Every failure in the session is a WARNING that disables further
queries; the session never raises into the pipeline.

### CLI publish API (`lading.cli.publish`)

The Cyclopts command has this signature:

```python
publish(
    workspace_root: Path | None = None,
    *,
    flags: PublishFlags = PublishFlags(),
    scope: PublishScope = None,
) -> str
```

`PublishFlags` (in `lading.cli_options`) is a frozen dataclass that Cyclopts
flattens onto the command line with `Parameter(name="*")`, so each field is its
own option with its help text, negative form, and environment default. The
entry point binds `scope` to pass the redaction context to checked publication.
Cyclopts does not expose it as a CLI option.

| Field                              | Option                                     | Default | Environment default         |
| ---------------------------------- | ------------------------------------------ | ------- | --------------------------- |
| `forbid_dirty`                     | `--forbid-dirty` / `--no-forbid-dirty`     | `None`  | —                           |
| `live`                             | `--live`                                   | `False` | —                           |
| `allow_unpublished_workspace_deps` | `--allow-unpublished-workspace-deps`       | `None`  | —                           |
| `skip_preflight`                   | `--skip-preflight` / `--no-skip-preflight` | `None`  | `LADING_SKIP_PREFLIGHT`     |
| `require_tag`                      | `--require-tag` / `--no-require-tag`       | `None`  | —                           |
| `sccache_stats`                    | `--sccache-stats`                          | `False` | `LADING_SCCACHE_STATS`      |
| `sccache_stats_json`               | `--sccache-stats-json`                     | `None`  | `LADING_SCCACHE_STATS_JSON` |
| `keep_staging`                     | `--keep-staging`                           | `False` | `LADING_KEEP_STAGING`       |
| `summary_json`                     | `--summary-json`                           | `None`  | `LADING_SUMMARY_JSON`       |
| `expect_digests`                   | `--expect-digests`                         | `None`  | —                           |
| `record_digests`                   | `--record-digests`                         | `None`  | —                           |

`cli_publish_options.publish_options(flags, command_runner, checked, environ)`
translates the bundle into `PublishOptions`: the tri-state `forbid_dirty` is
resolved against `live` by `_resolve_allow_dirty`, the tri-state
`allow_unpublished_workspace_deps` is resolved against `live` by
`_resolve_allow_unpublished_workspace_deps`, and the two sccache fields are
forwarded unresolved because a report path implying the measurement is the
publish command's decision (`create_session`). `_resolve_allow_dirty` returns
`not forbid_dirty` for an explicit value and `not live` when the flag is
omitted, so live publication forbids a dirty tree while a dry run allows one.
The `Annotated` aliases `SccacheStatsFlag` and `SccacheStatsJsonOption`, and the
`SCCACHE_STATS_*` parameters and environment-variable names, stay exported from
`cli_options` for integrations that import CLI annotations, as do
`SkipPreflightFlag`, `SKIP_PREFLIGHT_PARAMETER`, and `SKIP_PREFLIGHT_ENV_VAR`.

The CLI records the provenance of `skip_preflight`: `_skip_preflight_override`
turns the resolved tri-state into a `SkipPreflightDecision` carrying a
`SkipPreflightSource`. The source comes from the dispatch tokens that
`_recorded_command_tokens` publishes for the duration of `app(tokens)`, because
Cyclopts reports the value it resolved but not the input it came from, and a
command-line flag beats `env_var`. When the app is driven in-process the tokens
are absent: `_environment_boolean` credits the variable only when it spells the
value Cyclopts resolved, and anything else is labelled
`SkipPreflightSource.IN_PROCESS` rather than attributed to a command line that
was never parsed. Resolving an _absent_ flag against `[preflight] skip` stays
in the command layer.

### `_PublishExecutionOptions`

`_PublishExecutionOptions` is a frozen dataclass that carries the runtime flags
forwarded to every `cargo package` and `cargo publish` invocation within a
single `lading publish` run. Its fields are:

| Field                              | Type                        | Default | Purpose                                                                                 |
| ---------------------------------- | --------------------------- | ------- | --------------------------------------------------------------------------------------- |
| `live`                             | `bool`                      | —       | When `True`, omits `--dry-run` from `cargo publish`.                                    |
| `allow_dirty`                      | `bool`                      | —       | Passes `--allow-dirty` to both cargo subcommands.                                       |
| `allow_unpublished_workspace_deps` | `bool`                      | `False` | Dry-run-only override; see `allow_unpublished_workspace_deps` above.                    |
| `sccache_stats`                    | `bool`                      | `False` | Query sccache around every cargo build and log per-crate cache lines.                   |
| `sccache_stats_json`               | `Path \| None`              | `None`  | Write the sccache report here; implies `sccache_stats`.                                 |
| `environ`                          | `Mapping[str, str] \| None` | `None`  | Resolve live Cargo credential hints using this environment.                             |
| `locked`                           | `bool`                      | `False` | Pass `--locked --registry crates-io` to both Cargo subcommands for checked publication. |
| `verifier`                         | `ArchiveVerifier \| None`   | `None`  | Check package, publish and registry archives when `--expect-digests` is set.            |
| `archive_output`                   | `Path \| None`              | `None`  | Checked Cargo target and build output for this run.                                     |
| `redact`                           | `Callable[[str], str]`      | `str`   | Redact diagnostic text at the display boundary during checked publication.              |

The public `PublishOptions` dataclass is defined in `publish_options` and
re-exported from `publish`. The command converts it before dispatching.

### Publication orchestration helpers

`publish_options.validate_publication_options` checks the flags before
workspace planning or staging. It requires caller-resolved Cargo settings for
`--expect-digests` and restricts the sibling-dependency downgrade to dry runs.

`_prepare_publication` checks the working tree, validates the digest plan when
requested, checks live credentials, and runs pre-flight. A checked run
rediscovers the workspace after pre-flight and validates the final plan against
the expectations. The run checks the working tree before staging when the
chosen policy requires a clean checkout.

`publish_staged_dispatch.stage_and_dispatch` opens the staged workspace, strips
configured patches and checks registry selection from the staged crate
directories. It gives the run's outcome ledger to
`publish_pipeline.dispatch_publication` and renders the staging and archive
summaries after cleanup.

The live pipeline runs packaging and publication for each crate in plan order.
When an archive already served by crates.io matches the expectation, the
package phase records a skip and the publish phase carries that decision
forward. The dry-run pipeline packages all plan entries before its publication
phase. Both pipelines record explicit per-crate outcomes.

`publish_result` classifies Cargo results from the timed invocation and the
crate's plan context. It applies the dry-run index override and adds missing
credential hints for live Cargo errors. A relative `CARGO_HOME` in a hint
resolves against the staged crate directory.

`publish_preflight_arguments` builds the Cargo arguments and compiletest
environment for pre-flight. Its `_CargoPreflightOptions` carries extra Cargo
arguments, test exclusions, unit-test-only narrowing, environment overrides,
stderr-tail limits and the checked diagnostic redactor.

Design review (issue #72): `dispatch_publication` and
`_PublicationPipelineState` were assessed after contradictory static-analysis
advice (one finding asked for the extraction; another called the bundle and the
wrapper unnecessary). Both stay. `dispatch_publication` owns the pipeline-mode
logging and the dry-run two-phase sequencing, keeps `run()` linear, and is the
seam the dispatch tests exercise directly. `_PublicationPipelineState` keeps
the per-crate helper signatures within the four-argument lint ceiling and pins
the invariant that plan, preparation, and options are constructed together and
immutable for the pipeline's lifetime. The state also carries the injectable
`clock` (default `time.perf_counter`) that `_run_timed_cargo` times each cargo
invocation with, `position(crate)` renders the crate's `n/total` place in
`plan.publishable` for the progress lines, and the optional `sccache` field
holds the `SccacheSession` for the run (`None` unless instrumentation is on).
`dispatch_publication` enters `publish_cargo_phase.sccache_session()` for that
lifecycle: it creates the session after pre-flight, calls `begin()` before the
first cargo build and `finish()` in a `finally` once both pipeline branches
return. `_package_crate` and `_publish_crate` make one `record()` call after
each cargo invocation.

Publication dispatch deliberately differs by mode. Dry-run mode keeps the
historical two-phase pipeline: package every publishable crate, then run
`cargo publish --dry-run` for every crate. Live mode interleaves the pipeline
per crate: package the next crate, publish it, then advance to the next entry in
`PublishPlan.publishable`. That ordering lets dependent crates resolve newly
uploaded in-plan dependencies during a single live release train. The live
pipeline does not roll back earlier uploads if a later crate fails; reruns rely
on the already-published detection path to log and skip versions already
visible in the registry.

The index-lookup handling is split across the adapter and decision helper:

- `parse_index_lookup_failure(*, crate_name, subcommand, result: CargoSubprocessResult)`
  checks for one of Cargo's two crates.io index-miss diagnostic shapes after
  confirming the command failed. The version-selection shape pairs
  `failed to select a version for the requirement` with
  `location searched: crates.io index`; the absent-package shape pairs
  `no matching package named` with the same index marker. The second shape is
  the first-publication case for a newly extracted crate (issue #367). The
  function accepts a `CargoSubprocessResult` value object (carrying `exit_code`,
  `stdout`, and `stderr`) and returns a `CargoIndexLookupFailure` or `None`.
  Requiring both markers of a shape minimizes false positives from unrelated
  resolver, registry, or command failures.
- The adapter parses the missing crate name from Cargo's diagnostic. The
  version-selection regex accepts Cargo's backtick, single-quote, and
  double-quote delimiters around the requirement and captures the dependency
  name before `=`; the absent-package regex captures the name between the
  delimiters and `found`. Both search `stderr` before `stdout` because Cargo
  normally reports these failures on the error stream.
- `_handle_index_missing_version(failure, *, handling, error_cls)` applies the
  decision tree. If name extraction fails, the original Cargo failure stays
  fatal. If the parsed name is not in the publish plan, the failure is fatal
  with guidance to publish or index that dependency first. The helper checks
  projected availability by comparing publish-order positions and raises for
  out-of-plan, self, or late dependencies. If the parsed name is in the plan and
  `allow_unpublished_workspace_deps` is set, the helper logs a warning and
  continues; otherwise it raises with guidance to enable the dry-run
  unpublished workspace dependency override or follow the staged-publish
  workaround.

### Supporting types

`_IndexMissingVersionFailure` (frozen dataclass) Carries the four values
required by every fatal-path helper: `error_cls` (the exception type to raise),
`failure` (the `CargoIndexLookupFailure` that triggered the handler),
`failure_message` (the pre-formatted human-readable error string), and
`logger`. Constructing it once in `_handle_index_missing_version` and passing
it to helpers eliminates argument repetition and keeps each helper to two
parameters, satisfying the PLR0913 argument-count threshold.

`_IndexMissingVersionHandling` (frozen dataclass) Carries the ambient context
for the entire handler call: the active `PublishPlan`, the
`_PublishExecutionOptions`, and `logger`.

### Command-failure detail helpers (`lading.utils.process`)

`command_detail(stdout, stderr, *, secrets=()) -> str` returns the most
informative output stream for a failed command: stderr stripped of whitespace
when non-empty, otherwise stdout stripped, otherwise the empty string.

`append_detail(message, detail, *, separator=": ", secrets=()) -> str` appends
an _already-derived_ `detail` to `message` using `separator` only when `detail`
is non-empty. Reach for it when the caller has already computed the detail (for
example via `command_detail` to branch on its content) and must not derive it
twice — `_verify_clean_working_tree` inspects the detail to decide whether to
mention "is this a git repository?" before appending it.

`with_detail(message, stdout, stderr, *, separator=": ") -> str` is the
convenience wrapper that derives the detail with `command_detail` and appends
it with `append_detail` in one call.

All three are pure. `command_detail` and `append_detail` replace exactly the
`secrets` they are given and read no open secret scope, so their output depends
only on their arguments; a message they build without secrets is hidden where
it leaves lading, by the sinks of `lading.utils.secret_scope`.

These are the canonical home for the `(stderr or stdout)` failure-detail idiom.
Modules that render command failures (`lading.commands.lockfile`,
`lading.commands.bump_lockfiles`, `lading.commands.publish_preflight`,
`lading.commands.publish_index_check`, `lading.workspace.metadata`) must call
these helpers rather than re-implementing the idiom inline.

### Shared message helpers

`_MissingDependencyWording` carries the dependency name, reason, operator
guidance, and warning detail for one fatal index-missing-version path.
`_format_missing_dependency_failure` combines its reason and guidance with the
pre-formatted cargo failure. `_log_missing_dependency_failure` emits the
matching warning with a stable prefix.

`_raise_missing_dependency(context, wording)` owns that common sequence: it
formats the fatal message, logs the warning, and raises the exception class
selected by the caller. The per-path wording remains at the decision point.

### Fatal-path decisions

`_raise_name_extraction_failure(context)` handles a Cargo diagnostic whose
missing dependency name could not be parsed. For a parsed name,
`_validate_dependency_placement(context, handling, missing_name)` resolves the
current crate and dependency against the canonical publish order. It returns a
`_DependencyPlacement` when the dependency precedes the current crate, and
routes an absent, self, or later dependency through `_raise_missing_dependency`
using `_placement_wording` for the path-specific message.

`_downgrade_or_raise` then applies the caller's override setting. With the
unpublished workspace dependency override enabled, it records the downgrade
metric and logs the continuation; otherwise it calls
`_raise_missing_dependency` with wording for a dependency that is scheduled
correctly but not yet available on crates.io. `_placement_wording` keeps the
absent, self, and later-dependency messages together; `_downgrade_or_raise`
supplies the override-disabled wording.

#### Crate-name canonicalization

`_canonical_crate_name(name)` normalizes a crate name by replacing every hyphen
with an underscore. It is applied by building a canonical publish-order index
and looking up both the current crate and missing dependency by canonical name:

```python
publishable_name_indexes = {
    _canonical_crate_name(entry.name): index
    for index, entry in enumerate(handling.plan.publishable)
}
current_index = publishable_name_indexes.get(
    _canonical_crate_name(context.failure.crate_name)
)
missing_index = publishable_name_indexes.get(_canonical_crate_name(missing_name))
```

This is necessary because Cargo error diagnostics may report a missing
dependency using hyphens (e.g. `my-crate`), while the corresponding
`Cargo.toml` entry and the `PublishPlan` store the same package name with
underscores (e.g. `my_crate`). Without normalization, a hyphenated cargo
diagnostic would be incorrectly classified as an out-of-plan dependency and
raise a fatal error instead of triggering the downgrade path.

`_format_cargo_failure_message(command, crate_name, exit_code, output)`
assembles the human-readable error string that is embedded in every
`PublishPreflightError` or `PublishError` raised on a non-zero cargo exit. It
is a pure function with no side effects: given the cargo subcommand string, the
crate name, the numeric exit code, and the `(stdout, stderr)` pair, it returns
a formatted message that includes all four values. Using a single function for
message construction keeps the error format consistent across the packaging and
publish phases and makes snapshot testing straightforward.

### Shared TOML coercion (`lading.toml_coerce`)

`lading.toml_coerce` is the canonical home for the TOML scalar, sequence, and
mapping coercion helpers shared by `lading.config` and
`lading.workspace.models`. Each helper takes an `error` keyword naming the
`LadingError` subclass to raise, and both consumers bind their domain error
type once with `functools.partial` (`ConfigurationError` in `config`,
`WorkspaceModelError` in `models`); neither module re-declares a coercer. The
canonical error-message shape is
`{field} must be {expected}; received {type(value).__name__}.` and is pinned by
property and snapshot tests in `tests/unit/test_toml_coerce.py`.

`optional_string_field(table, key) -> str | None` is the lenient counterpart
for documents read without validation, such as Cargo's credentials file. It
takes no `error` keyword and never raises: it returns `table[key]` when `table`
is a mapping holding a string there, and `None` when `table` is not a mapping
(a scalar or a list where a table should be), when the key is missing, or when
the value is not a string. `lading.runtime.credentials` uses it to read
`registry.token` and `registries.<name>.token`, so a malformed entry
contributes no token rather than failing the run.

### Module size extractions (issue 108)

To keep source files within the 400-line guideline, the following
responsibilities live in dedicated modules, imported by their original homes:

- `lading.commands.bump_manifests` — per-manifest version and
  dependency-section rewriting plus the `_BumpContext` construction contract
  (imported by `bump`).
- `lading.commands.bump_pipeline` — bump run-sequence orchestration across
  manifests, documentation, readmes, and lockfiles (imported by `bump`).
- `lading.commands.bump_manifest_rewrite_filesystem` — confined resolution,
  member filtering, and UTF-8 reads for configured rewrite manifests.
- `lading.commands.bump_manifest_rewrites` — dependency and string-value
  rewrite planning without filesystem access.
- `lading.commands.bump_prepare_manifest_rewrites` — prepares confined fixture
  rewrites as `FIXTURE_MANIFEST` proposals on the bump plan.
- `lading.commands.publish_pipeline` — per-crate package and publish execution,
  result handling, and live/dry-run dispatch (imported by `publish`).
- `lading.commands.publish_release_gate` — release-provenance checks around the
  pre-flight and before staging (imported by `publish`).
- `lading.commands.publish_run_state` — the records and worktree guard that the
  publish stages share (imported by `publish`).
- `lading.commands.publish_staged_dispatch` — staged manifest preparation,
  dispatch and the run summary (imported by `publish`).
- `lading.commands.publish_staging` — workspace copy preparation, cleanup, and
  staged crate path resolution (imported by `publish`).
- `lading.workspace.graph_build` — builders converting `cargo metadata`
  output into workspace models; the error-bound coercion helpers live in
  `lading.workspace._coercion` (both imported by `workspace`).
- `lading.cli_options` — Cyclopts argument declarations, version-argument
  validation, and public compatibility aliases for CLI annotations (re-exported
  by `cli`). Runtime CLI signatures keep their `Annotated` metadata inline
  because Cyclopts does not unwrap PEP 695 aliases while constructing options.
- `lading.cli_app` — the shared `cyclopts.App` instance, imported by both the
  command adapters in `cli` and the process entry point.
- `lading.cli_helpers` — workspace-override parsing, tri-state flag labelling,
  dispatch-token recording, and logging setup (re-exported by `cli`).
- `lading.cli_entrypoint` — process startup, configuration loading, dispatch,
  and translation of preflight and workspace failures into exit codes (imported
  by `cli`).
- `lading.cli_runner` — selection of the cmd-mox, plain or redacting command
  runner for one invocation (`_select_runner`, re-exported by `cli`, where
  tests replace it).
- `lading.cli_environment.read_cargo_environment` resolves the Cargo
  environment for a checked publish and returns credential-file failures. The
  caller reports the failures once it has added the collected tokens to its
  scope.
- `lading.cli_publish_options.publish_options` maps `PublishFlags`, the command
  runner, an optional `CheckedPublishContext` and supplied environment into
  `PublishOptions`. The `cleanup` option is the inverse of `keep_staging`. It
  forwards the labelled pre-flight override to the command's policy.
- `lading.cli_redaction` opens protection before parsing and renders safe
  diagnostics. The entry point binds the parent scope to the parsed publish
  command through a non-CLI parameter after Cyclopts parses the flags.
- `lading.utils.secret_scope` passes the values a run hides explicitly to
  subprocess and display sinks. Each child receives its parent from its caller.
  The child sanitizes escaping exceptions and returns learned values to the
  parent before its protection ends.
- `lading.utils.exception_redaction.scrub_value` masks strings in structured
  values and log extras. Its traversal tracks identities so cyclic containers
  terminate. Objects whose display fails use the `<unrenderable>` fallback.
  `sanitize_exception` masks exception arguments, attributes, causes and
  contexts, and repairs cycle links if it has to replace an exception.
  `use_secrets` applies it when an exception leaves a checked scope.
- `lading.utils.log_redaction` owns a single temporary `LogRedaction` handle
  during checked commands. It is the installed record factory and owns the
  wrapper for record extras, the handler filter and the active scopes. A lock
  serializes registration and teardown. The last scope restores the prior
  logging hooks. Record emission reads the immutable scope snapshot.
- `lading.runtime.credentials.read_credential_files(cargo_home)` returns a
  `CredentialFileRead` containing tokens from Cargo's `credentials.toml` and
  legacy `credentials` and a failure for each inaccessible, malformed or
  non-regular file. Missing files contribute neither tokens nor failures. The
  reader does not log. The CLI protection scope and the redacting runner call
  `warn_about_credential_files` after combining file tokens with the known
  values. The warning includes the redacted path and failure type.

### In-process metrics (`lading.utils.metrics`)

`lading.utils.metrics` is a process-local metrics accumulator. Counters are
recorded with `increment_counter(name, **labels)` and flushed as a single
structured JSON log line at interpreter exit (`emit_summary`, registered via
`atexit`); runs that record no metrics emit nothing. The module deliberately
avoids exporter dependencies such as `prometheus_client` or `statsd`: a lading
invocation is a short-lived CLI process whose logs are already aggregated, so
the summary line is the operational boundary. Tests use `counter_value`,
`duration_stats`, `snapshot`, and `reset` as deterministic seams.
[ADR-004](adrs/adr-0004-in-process-metrics-backend.md) records this backend
decision, including why label values such as `missing_crate` are kept verbatim
rather than bucketed.

Defined metrics:

| Metric                           | Labels                        | Incremented when                                                                                                                                                                                                                                                                                                                                                                                                                    |
| -------------------------------- | ----------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `publish.index_lookup_downgrade` | `subcommand`, `missing_crate` | `_handle_index_missing_version` downgrades a crates.io index-lookup failure to a warning (in-plan, override enabled).                                                                                                                                                                                                                                                                                                               |
| `lockfile.discovered`            | (none)                        | Incremented by tracked-lockfile count when discovery observability is enabled; dry-run bump projection suppresses it.                                                                                                                                                                                                                                                                                                               |
| `lockfile.discovery.failed`      | `reason`                      | Incremented once per failed tracked-lockfile discovery; `reason` is `not_git` or `git_error`. Failure counting ignores the discovery observability switch, which suppresses success telemetry only.                                                                                                                                                                                                                                 |
| `lockfile.regenerate`            | `outcome`, `cause`            | Incremented per successful or failed lockfile regeneration; `cause` is `none`, `validation`, `command_spawn`, `runner_value`, or `cargo_exit`.                                                                                                                                                                                                                                                                                      |
| `lockfile.regenerate.duration`   | (none)                        | Total duration observation around each lockfile-regeneration run.                                                                                                                                                                                                                                                                                                                                                                   |
| `lockfile.validate`              | `outcome`                     | One increment per `validate_lockfile_freshness` call; `outcome` is `fresh`, `stale`, or `failed`.                                                                                                                                                                                                                                                                                                                                   |
| `lockfile.validate.duration`     | (none)                        | Duration observation around each `cargo metadata --locked` probe.                                                                                                                                                                                                                                                                                                                                                                   |
| `publish.cargo.duration`         | `subcommand`, `crate`         | One duration observation per `cargo package` or `cargo publish` invocation in the publish pipeline, successful or not (issue #251).                                                                                                                                                                                                                                                                                                 |
| `publish.provenance.check`       | `check`, `outcome`            | One increment per started release-provenance check on a live publish (issue [#379](https://github.com/leynos/lading/issues/379)); `check` is `release_version`, `local_tag`, `remote_tag`, `crate_versions`, or `head_stable` (the post-pre-flight guard that `HEAD` still names the verified commit), and `outcome` is `passed`, `failed`, `warning`, or `error`. A disabled check, or one enabled for a dry run, records nothing. |
| `publish.crate`                  | `crate`, `outcome`            | One increment per planned crate when a publish run ends, including on failure; `outcome` is `published`, `dry_run_ok`, `already_published`, `dry_run_downgraded`, `failed`, or `not_attempted` (issue [#380](https://github.com/leynos/lading/issues/380)).                                                                                                                                                                         |
| `publish.sccache.query`          | `outcome`                     | One increment per sccache statistics query while instrumentation is on (`--sccache-stats`, or a `--sccache-stats-json` path, which implies it); `outcome` is `success` or `failure` (issue [#252](https://github.com/leynos/lading/issues/252)).                                                                                                                                                                                    |
| `publish.staging`                | `outcome`                     | One increment per `_recorded_stage` attempt; `outcome` is `success`, `rejected` when the exclusions cannot be used, `inspection_failed` when the workspace cannot be read to check them, or `failed` for any other error.                                                                                                                                                                                                           |
| `publish.staging.duration`       | (none)                        | Duration observation around each `_recorded_stage` attempt, from exclusion validation to a finished copy, successful or not.                                                                                                                                                                                                                                                                                                        |
| `publish.archive_check`          | `outcome`                     | `ArchiveVerifier` decides an archive outcome under `--expect-digests`; `outcome` is `verified`, `already_published`, `conflict`, `mismatch`, `unverified`, or `unavailable` (issue #419).                                                                                                                                                                                                                                           |
| `publish.archive_fetch`          | `result`                      | One increment per crates.io archive download attempt under `--expect-digests` (`publish_registry_telemetry.FetchTelemetry`); `result` is `succeeded`, `not_published`, `retried`, or `unavailable`, never a URL or error text.                                                                                                                                                                                                      |

Duration metrics aggregate a count and total seconds per label set via
`observe_duration` / `duration_stats` and appear in the exit summary with
`count` and `total_seconds` fields.

### Command runners (`lading.runtime`)

`lading.runtime` owns the shared `CommandRunner` protocol and the production
`subprocess_runner` adapter. Command modules type against this protocol so
tests can inject cmd-mox or recording runners without depending on
publish-specific infrastructure.

Both runners accept a keyword-only `controls: CaptureControls | None`, and
`CaptureControls` carries **both** echo settings: `echo_stdout` and
`echo_stderr`, each of which suppresses mirroring for its stream while still
capturing the text. It also carries `timeout`, a deadline for the whole
invocation, and `max_capture_chars`, a per-stream capture cap that still drains
the pipe so a chatty child cannot block. The defaults mirror both streams and
wait indefinitely, so an unset `controls` keeps the historical behaviour.
Bundling keeps the shared port at four parameters and groups the properties of
an invocation whose diagnostics the caller handles itself: it must not be shown
unsanitized, and it must not hang. Callers write
`controls=CaptureControls(echo_stdout=False)`; `echo_stdout` is not a separate
argument.

Cuprum owns termination. When a deadline expires, cuprum terminates the child,
escalates to a kill after `cancel_grace`, reaps it, and raises its
`TimeoutExpired`, which the adapter translates to `CommandTimeoutError`.
Termination happens _after_ the deadline, so it cannot itself be bounded by it:
the adapter sets `cancel_grace=min(2 s, max(timeout / 5, 0.1 s))`, the same
scaling the previous backend used, and reports the measured cleanup as
`termination_seconds` alongside the configured deadline. A caller that wraps
the runner in its own timeout must allow for that grace as well as the
deadline. A timed invocation runs in its own process group on POSIX
(`ProcessGroupPolicy.OWN_GROUP`), so the signal also reaches descendants that
inherited its pipes; an untimed invocation keeps the default group, so terminal
signals reach the child exactly as before. Beta3 bounds post-exit work, so a
descendant holding an inherited pipe cannot keep a _timed_ run open past its
deadline (its output is captured up to the deadline and then the run settles).
An _untimed_ run whose descendant holds a pipe waits for that pipe, as cuprum's
`run_sync` does; `CommandDrainError` remains in the error surface for callers
that handled it, but the adapter no longer raises it. The environment
normalization and the names-only override log live in
`lading/runtime/process_env.py`, and the redaction wrapper in
`lading/runtime/redacting_runner.py`, so the adapter module stays within the
file-size ceiling. A caller that must sanitize before display passes
`controls=CaptureControls(echo_stderr=False)`; the captured text is still
returned. `lading.commands.publish_execution._invoke` forwards the controls.
The DEBUG record for an invocation lists the _names_ of environment entries
that differ from the inherited process environment, never their values. The
cmd-mox runner honours `echo_stderr` and applies `timeout` to a locally
executed passthrough subprocess; its IPC call is bounded by `CMOX_IPC_TIMEOUT`
instead.

The production runner decodes subprocess output as UTF-8 and captures the
decoded text independently from output mirroring. Mirroring first uses the
configured text sink. If that sink rejects the payload with
`UnicodeEncodeError`, the runner flushes it and writes the exact UTF-8 bytes to
its binary `buffer`. A text-only sink without a binary buffer is disabled for
the remainder of that stream so capture can continue without corrupting or
truncating subprocess output.

`lading.commands.publish_execution` still owns publish-specific error mapping
around command execution. `lading bump` uses the runtime runner directly for
lockfile refreshes. Ordinary publication uses `publish_execution.invoke` and
checked publication uses `publish_execution.redacting_invoke`. Both map
subprocess spawn and argument failures to `PublishPreflightError`.

#### The cuprum adapter contract

Roadmap 5.2 implemented the cuprum adapter behind the existing `CommandRunner`
port (issue #450). `lading/runtime/subprocess_runner.py` is that adapter: it is
the one production spawn site, it runs every command through
`scoped(catalogue=...)` and `sh.make(...).run_sync(...)`, and
`LADING_CATALOGUE` is now live enforcement rather than a staged registration
point. The policy below describes what the adapter does, not what it must do.

Cuprum also executes processes elsewhere in the tree, and those paths are
independent of this port rather than instances of it:
`tests/helpers/cuprum_harness.py` executes child interpreters via `run_child`
to pin dependency behaviour, and `tests/helpers/test_commands.py` runs `git`,
`make`, and the interpreter under a test-only catalogue for fixture setup. Keep
these fixtures outside `CommandRunner`. Reuse `test_commands.run` for native
captured results and `run_checked` for setup that must succeed. Supply the
complete child environment when filtering inherited variables. A supplied
mapping replaces the parent environment.

For a staging probe that must remain alive during an assertion, use
`async with test_commands.ready_python(...)`. The child creates the fresh
marker named by its last argument after taking the lock or staging the copy.
The helper watches for early exit and times out a missing handshake. Keep
signals and waits inside the context. Its owner kills any remaining child and
joins the wait task on exit. Use `run_checked` for a one-shot lock probe.

The normative statement is
[design §7.6](lading-design.md#76-adapter-compatibility-policy-step-515); [ADR-015](adrs/adr-0015-record-command-runner-adapter-compatibility-policy.md)
records the decision and the rejected alternatives. This subsection is the
short form a maintainer needs before touching the runner.

- **Result.** The signature and `(exit_code, stdout, stderr)` result are
  unchanged. Both streams are always captured, and a non-zero exit is data. A
  module that runs commands through `CommandRunner` does not import a cuprum
  type; that is the point of the port. Cuprum use elsewhere is unaffected and
  stays as it is: `scripts/release_gh.py` owns the release catalogue and its own
  `gh` process edge, and `tests/unit/test_cuprum_policies.py` and
  `tests/unit/test_cuprum_echo_policies.py` import cuprum directly to pin the
  dependency's behaviour. The rule is scoped to runner callers, not to every
  module in the repository.
- **Failures.** Map cuprum's preparation errors, then the launch `OSError`, and
  do not infer the class from the hierarchy: `ForbiddenProgramError` is an
  `OSError`, so a blanket handler reports policy rejection as a missing binary.
  Preparation failures are `CommandPreparationError`, a `LadingError` of their
  own, so they cannot reach the existing spawn translations. The
  `lockfile.regenerate` cause labels in
  `lading/commands/bump_lockfile_regeneration.py` include a
  `command_preparation` value, and the metric table above records it.
- **Environment.** `env=None` inherits; any mapping replaces. Compose with
  `normalize_environment` and `c_locale_env`, then pass
  `ExecutionContext(env=..., env_mode=EnvMode.REPLACE)`. Never mutate
  `os.environ`.
- **Authorization.** Pass the catalogue explicitly and use a narrow scope.
  Register a resolved executable path as an exact-path `Program` in the _same_
  per-invocation catalogue the adapter activates and builds from: nested
  catalogue scopes intersect, so a separate local catalogue would be denied. A
  configured `RUSTC_WRAPPER` may be bare or relative, and the two resolve
  differently: a bare name (including `./sccache`, which `Path` normalizes to
  `sccache`) goes to `PATH`, while a value containing a separator such as
  `bin/sccache` goes to `cwd`. Preserve that split, require an existing
  executable, and register the resolved path. A basename match does not
  authorize. `bind_executable()` is the alternative when a logical name must
  survive, and it does not widen the allowlist -- but it does not authorize the
  bound file either, so a binding must authorize that path separately. See
  design §7.6.3.
- **Relay.** Select `capture=True`, the caller's `echo_stdout`,
  `echo_stderr=True`, `max_echo_line_bytes=None`, and
  `BrokenPipePolicy.BEST_EFFORT`, and echo through a text-only facade over
  `write_to_relay_sink` that exposes no `.buffer`. The facade's ADR-007 event
  records a relay decision; a `relay_fallbacks` entry records a failure the
  facade did not absorb. Never emit both for one decision.
- **Boundary.** Positional arguments only, caller-owned command construction,
  three distinct stdin meanings, unchanged cmd-mox IPC, no nested
  `asyncio.run()`, and exactly one invocation log record.

#### Timed per-crate cargo invocations

`publish_execution._run_timed_cargo(invocation, *, runner, clock, sink)` runs
one `_CargoInvocation` (the command tuple, the staged crate root as `cwd`, and
the `crate_name`) through the runner and returns a `_TimedCargoResult` with the
exit code, captured `stdout` and `stderr`, and `elapsed_seconds`. The clock is
injectable and defaults to `time.perf_counter`; the pipeline passes
`_PublicationPipelineState.clock`, so tests inject a scripted clock and assert
exact figures. The pipeline supplies a `PublishMetrics` sink. It records
`publish.cargo.duration` with `subcommand` and `crate` labels inside a
`finally`, so a non-zero exit and a raising runner are timed like a success.
`_package_crate` and `_publish_crate` log the crate's `n/total` position on the
start line and repeat it with the elapsed seconds on the success line.

#### Publish outcome ledger

`publish_outcomes` owns the per-run `PublishLedger`: one `CrateRecord` per
planned crate, each holding package and publish `PhaseResult` values, an
optional observed registry, and a failure detail. The pipeline calls
`begin_phase` before a helper and `complete_phase` with the helper's explicit
`PhaseCompletion`; it does not record outcomes by catching exceptions.

`publish_result` owns the classification of a completed `cargo publish`
invocation: success, already published, tolerated downgrade, or fatal failure.
It extracts display-only registry evidence and raises the existing publish
errors; `publish_failure_message` renders the shared per-crate failure line.
`publish.run` owns the single `ledger.abort(error)` call and the single
`PublishOutcomeFinalizer`, which runs from a `finally` block after staging
cleanup.

Outcome reporting is split into a pure query and one command.
`publish_outcome_report.build_report` turns the plan, ledger, mode, and error
into a `PublishOutcomeReport` without logging, metrics, or I/O.
`format_summary_lines` and `render_json_payload` are pure renderers of that
value. `publish_outcome_finalizer.PublishOutcomeFinalizer` is the only command:
it logs the summary, records `publish.crate` once per planned crate, and
optionally writes the `--summary-json` report. Its counter and writer sinks are
injectable, it guards against repeated finalization, and it suppresses its own
failures so reporting cannot mask the publish result.

`cargo_registry_output.extract_published_registry` reads Cargo's
`Published … at registry …` or `Uploaded … to registry …` status line, strips
forced-colour ANSI escapes, and returns a registry only when the line names the
current crate and version exactly once. Unconfirmed evidence is reported as
`registry unknown`. Checked publishes pass `--registry crates-io` to Cargo.
Ordinary publishes leave registry selection to Cargo. The extracted registry is
display evidence in both cases.

#### Stream relay helpers

`lading.runtime.echo_facade.EchoFacade` is the sink cuprum writes decoded child
output to. It exposes only `write` and `flush` (never a `buffer` attribute,
which cuprum would prefer and write raw bytes to), applies redaction to the
mirror alone, and delegates each write to
`lading.runtime.stream_relay.write_to_relay_sink`.

`lading.runtime.stream_relay` owns the encoding policy the facade relies on.
`format_thread_name(program, stream)` turns the executable path and stream name
into the deterministic, filesystem-safe name used by the stdin writer and the
cmd-mox relay double. `write_to_relay_sink(sink, binary_sink, stream, payload)`
mirrors one decoded payload and returns the updated `(sink, binary_sink)` pair;
the facade retains both returned values as the active sink state for the next
chunk. The required `stream: StreamName` argument is `"stdout"` or `"stderr"`
and identifies the child pipe. `write_to_sink(sink, payload, stream)` is the
one-shot form the cmd-mox buffered echo uses.

Before a fallback, payloads use the text sink's normal encoding. If that write
raises `UnicodeEncodeError`, the helper flushes the text sink and writes the
payload as exact UTF-8 bytes through `sink.buffer`. The returned binary sink
selects persistent binary mode, so all later chunks use UTF-8 bytes rather than
switching back to text encoding. If the text sink has no binary buffer, the
helper returns a disabled `(None, None)` state; subprocess capture continues
independently and retains the complete decoded output.

The relay states its text parameter as `TextSink`, a `Protocol` declaring only
`write` and `flush`. `typing.TextIO` names the concrete `io.TextIOWrapper` in
typeshed and is nominal, so a stream that wraps its own binary buffer — the
streams the relay is designed to fall back through — would not be assignable to
it. The protocol deliberately omits the optional `buffer`; the fallback
discovers that attribute dynamically and treats its absence as "disable
mirroring for this stream", so requiring it would forbid the very sinks the
relay must tolerate. Use `TextSink` for parameters that only write text and may
need a binary-buffer fallback; use `typing.TextIO` where a real text stream is
required. It lives in `lading.runtime.stream_relay` and is imported directly
from there by `lading.runtime.echo_facade` and `lading.testing.cmd_mox_runner`.

#### Relay observability

`lading.runtime.relay_events` emits one `INFO` record for each relay decision.
The record message is `relay observability event: %s`, with a frozen
`RelayEvent` as its sole parameter. The event contains exactly these bounded
fields:

| Field            | Stable values                         | Meaning                                                           |
| ---------------- | ------------------------------------- | ----------------------------------------------------------------- |
| `operation`      | `relay_mirror`                        | Mirroring decoded child output to a parent stream.                |
| `stream`         | `stdout`, `stderr`                    | The child stream whose mirror changed state.                      |
| `transition`     | `text_to_binary`, `disable_mirroring` | Select the parent binary buffer, or stop parent-stream mirroring. |
| `error_category` | `unicode_encode`, `broken_pipe`       | A parent encoding rejection, or a closed parent pipe.             |

Events never contain subprocess payloads, decoded output, command arguments, or
other unbounded subprocess data. This per-decision contract is separate from
the aggregate exit-time metrics in `lading.utils.metrics`; see
[ADR-007](adrs/adr-0007-relay-observability-events.md).

The cmd-mox runner validates `CMOX_IPC_TIMEOUT` in `_resolve_cmd_mox_timeout`.
The two operator-facing messages it raises live as a single source of truth in
the module constants `INVALID_IPC_TIMEOUT_MESSAGE` and
`NON_POSITIVE_IPC_TIMEOUT_MESSAGE` in `lading/testing/cmd_mox_runner.py`; their
values are pinned by a syrupy snapshot. See the
[cmd-mox usage guide](./cmd-mox-usage-guide.md#environment-variables) for the
operator-facing description of the variable and its failure modes.

`lading.utils.commands.LADING_CATALOGUE` is the live cuprum programme catalogue
(cargo, git, sccache). `lading/runtime/subprocess_runner.py` derives a
per-invocation catalogue from it with `catalogue_for(program)` — the shared
programmes plus the exact program the call names — and runs under
`scoped(catalogue=…)`. A program the catalogue does not name is refused before
anything is spawned, as a `CommandPreparationError`.

Every scoped-context call site in the repository already uses the beta forms —
`scoped(catalogue=…)`, `sh.make(program, catalogue=…)`, and
`run_sync(output=RunOutputOptions(…))`. They were corrected in 5.1.4 in the
same commit as the pin. The interface reference in
[design §7](lading-design.md#7-command-execution-migration-phase-5) describes
the same forms and notes when `ScopeConfig` is still the right tool.

No test may reach a real `gh` or a real GitHub account. Every test that runs
the uploader in a child process goes through `tests/helpers/gh_stub.py`, which
installs a recording stub first on `PATH` and verifies with `shutil.which` that
its stub is the one that resolves, removes `GH_TOKEN` and `GITHUB_TOKEN`, points
`GH_CONFIG_DIR` at an empty directory so a stored login cannot be used, sets
`GH_HOST=stub.invalid` and `GH_PROMPT_DISABLED=1`, and uses the tag
`v0.0.0-stub`, which cannot exist. New tests that execute the uploader must use
that helper rather than building their own environment.

#### Subprocess invocation logging

`subprocess_runner` emits **exactly one** log record per external command
invocation:

- **INFO** — `Running external command: <cmd> [<args>]` (with an optional
  `(cwd=<path>)` suffix when a working directory is supplied). This is the
  operationally visible record.
- **DEBUG** (separate, only when environment overrides are present) — a
  redacted summary of the environment variables that differ from the ambient
  process environment.

No second invocation record is emitted at DEBUG level. Any regression that
reintroduces a second invocation log at any level is pinned by the tests in
`tests/unit/test_command_runner_logging.py`.

### Publish and preflight records (`lading.config_publish_preflight`)

`lading.config_publish_preflight` owns the frozen records for the `[publish]`
and `[publish.preflight]` tables: `PublishConfig`, `PreflightConfig`, their
`from_mapping` constructors, and the key sets each table accepts. The module
depends on `lading.config_validation` for coercion and raises
`ConfigurationError` (from `lading.exceptions`) on an unknown key or an invalid
value. `lading.config` re-exports the records and assembles them into
`LadingConfig`, so command code imports the record types from either module.
Configured manifest rewrites follow the same split in
`lading.config_manifest_rewrites`.

### Pre-flight validation (`publish_preflight`)

`lading.commands.publish_preflight` performs workspace validation before any
crate is packaged or published. It is the canonical (and only) home of
`_run_preflight_checks` and its helpers. `publish.py` calls the module directly
and holds no aliases or wrappers for its names; tests that patch or invoke
pre-flight helpers must target `publish_preflight` itself. The worktree guard
is a separate stage in `lading.commands.publish_worktree`, called by
`publish.run()` before this module; `publish_preflight` never probes the tree
itself. The entry point is:

```python
_run_preflight_checks(workspace_root: Path, request: PreflightRequest) -> None

PreflightRequest(
    configuration: LadingConfig,
    runner: CommandRunner | None = None,
    skip: SkipPreflightDecision | None = None,
)
```

The inputs travel as one frozen `PreflightRequest` rather than separate keyword
arguments: the skip policy, the configuration, and the injected runner are
constructed together at each call site, and the bundle keeps the entry point
inside the repository's argument-count ceiling.

The function verifies the tracked lockfiles are fresh, then executes
`cargo check` and `cargo test` in a temporary `--target-dir` to keep preflight
artefacts separate from the workspace's own target directory. A non-zero exit
from any step raises `PublishPreflightError` with a descriptive message.

| Helper                         | Purpose                                                                                       |
| ------------------------------ | --------------------------------------------------------------------------------------------- |
| `_compose_preflight_arguments` | Builds the base `cargo` argument tuple for a given target directory and `--all-targets` flag. |
| `_preflight_argument_sets`     | Returns `(check_args, test_args)` tuples adapted for unit-test-only mode.                     |
| `_run_cargo_build_checks`      | Runs the `cargo check`/`cargo test` pair inside the throwaway target directory.               |
| `_run_cargo_preflight`         | Executes a single `cargo check` or `cargo test` invocation and raises on failure.             |

#### Working-tree guard (`publish_worktree`)

`lading.commands.publish_worktree` owns the dirty-tree stage. `publish.run()`
calls `_verify_clean_working_tree()` after option validation, configuration
resolution, and runner selection, before `_run_preflight_checks()` and before
workspace loading for direct callers. The guard runs whenever
`PublishOptions.allow_dirty` is `False`, regardless of `--skip-preflight`.

The guard runs
`git status --porcelain=v1 -z --untracked-files=normal --ignore-submodules=none`
with `echo_stdout=False` in the workspace root. The explicit untracked mode
overrides `status.showUntrackedFiles`, and the submodule mode overrides
`submodule.<name>.ignore`, so a repository display preference cannot hide dirty
content. The guard removes `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`,
`GIT_OBJECT_DIRECTORY`, and `GIT_COMMON_DIR` from the environment, so inherited
selectors cannot point Git at another repository. It parses NUL-delimited
records, keeps the two status columns intact, consumes the following record as
the source of a rename or copy, and renders paths relative to the repository
root. The report lists at most 20 entries plus a remainder count, then raises
`PublishPreflightError`. A non-zero `git status` preserves `command_detail`,
and a missing repository is named specially. The configured `[preflight].env`
overlay reaches the git invocation through the same environment helper the
pre-flight uses.

The guard runs once before `_run_preflight_checks()` and once after workspace
discovery, immediately before staging copies the workspace. Both the pre-flight
and `cargo metadata` run in the live workspace and can rewrite a tracked file
or generate a lockfile, so the second check is what keeps such a mutation out
of the staged copy.

Git status hides changes to tracked files marked `assume-unchanged` or
`skip-worktree`. When the status snapshot is otherwise clean, the guard asks
Git for the repository root, then reads `git ls-files -v -z` and
`git ls-files -s -z` from that root, so flags anywhere in the repository are
considered even when the workspace is a subdirectory. No pathspec is used, so
an inherited `GIT_LITERAL_PATHSPECS` cannot disable the probe. For every
non-normal tag it compares the stage-zero mode and blob with the working tree:

- A missing `assume-unchanged` path is a deletion; a missing `skip-worktree`
  path is a sparse-checkout entry and is not reported.
- A regular file must match the index blob with `git hash-object -- <path>`.
  When `core.fileMode` is enabled (the default), its owner-executable bit must
  also match; a `0755` to `0654` change is real. When `core.fileMode` is false,
  the mode is not compared.
- A symlink's raw `os.readlink` target must match the blob content from
  `git cat-file -p`. When `core.symlinks` is false, a regular file's raw bytes
  must match the link text instead.
- A type change is a difference.

The stage is split by concern, and `publish_worktree` imports the other two:

| Module                                    | Responsibility                                                                                                                                                                                                                      |
| ----------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `lading.commands.publish_worktree`        | Stage entry point `_verify_clean_working_tree`, the NUL-delimited porcelain v1 parser (`_parse_dirty_paths`, `_DirtyPath`), failure classification, and the dirty-path report assembly. Imports the other two modules.              |
| `lading.commands.publish_worktree_index`  | Repository-wide index probing: `_GuardGit` (runner plus scrubbed environment), `_scrubbed_environment`, `_hidden_index_changes`, `_initialized_submodules`, and the gitlink, symlink, and mode comparisons. Exported via `__all__`. |
| `lading.commands.publish_worktree_report` | `_bounded_report`, the generic renderer that limits a report to 20 entries and adds a remainder count. Both sibling modules import it.                                                                                              |

`publish.run()` composes them and owns the mode-dependent policy. The
dependency direction is one-way: both guard modules depend on
`publish_worktree_report`, and `publish_worktree` depends on
`publish_worktree_index`; the reverse never holds.

The repository root keeps trailing spaces; only Git's line terminator is
removed. Initialized submodules are found from gitlink entries (mode `160000`)
and verified recursively with the same guard. A clean flagged gitlink is
compared with the submodule's `HEAD` and accepted. A gitlink whose path is
absent, or holds an empty directory, has no working content and is skipped,
matching an uninitialized checkout; a non-empty directory without a `.git`
entry, or a non-directory at the gitlink path, is reported because the guard
cannot tell what it holds.

An index-flagged path whose name is not valid UTF-8 fails closed, because the
runner's UTF-8 replacement decoding cannot identify it safely. `git ls-files`,
`git hash-object`, or `git cat-file` failures also fail the guard closed with
Git's diagnostic.

The subprocess runner decodes output as UTF-8 with replacement, so a visible
status path containing non-UTF-8 bytes cannot be rendered faithfully. When a
parsed path contains the replacement character, the guard fails closed with a
message asking the operator to rename the paths or use `--no-forbid-dirty`; it
takes no second snapshot and prints no lossy path. A filename containing a
literal U+FFFD is indistinguishable after decoding and also fails closed, a
safe false positive that the message describes.

When `allow_dirty` is `True` and `live` is also `True`, `publish.run()` logs
one WARNING before the pre-flight; ordinary dry runs stay silent. The guard is
a separate stage, so the `publish.preflight` counter and duration observation
exclude its time and its failures. No guard-specific metric is recorded.

#### Skipping the build checks (`publish_skip`)

`lading.commands.publish_skip` owns the decision to skip the pre-flight's
compilation-heavy work and nothing else: `SkipPreflightDecision` pairs the
boolean with a human-readable source, and `resolve_skip_preflight` returns a
caller's override or the `[preflight] skip` setting labelled with
`SkipPreflightSource.CONFIGURATION`. `_run_preflight_checks` logs that source
when it skips, so a publish log never reads as though the checks ran.

The split of what a skip removes is deliberate and is a contract, not an
implementation detail:

| Step                                                                                   | Skipped           | Why                                                                                  |
| -------------------------------------------------------------------------------------- | ----------------- | ------------------------------------------------------------------------------------ |
| `preflight.aux_build` commands                                                         | Yes               | They exist to prepare the cargo checks that no longer run.                           |
| `cargo check` and `cargo test`                                                         | Yes               | This is the duplicated work: 883 s of a 936 s warm-cache Linux publish step.         |
| `git status --porcelain=v1 -z --untracked-files=normal --ignore-submodules=none` guard | Not in this stage | Runs from `publish.run` before and after the pre-flight, so a skip cannot remove it. |
| `Cargo.lock` freshness guard                                                           | No                | One `cargo metadata` call; a stale lockfile still produces a wrong publication.      |

Provenance is resolved in the CLI adapter rather than the command layer,
because only the adapter can distinguish `--skip-preflight` from
`LADING_SKIP_PREFLIGHT`; see
[CLI publish API](#cli-publish-api-ladingclipublish) for how the dispatch
tokens decide. `SkipPreflightSource` is a closed enumeration because it is also
a metric label.

Every pre-flight records two metrics, whether it skips or not:
`publish.preflight` counts the run with `mode` (`skipped` or `executed`) and
`source`, and `publish.preflight.duration` observes the elapsed time with
`mode`. Both are recorded in a `finally` block, so a pre-flight that raises is
still counted. Neither includes the working-tree guard: that stage runs before
`_run_preflight_checks()` and its time and failures are outside these
observations.

### Per-crate publication helpers

`lading.commands.publish_pipeline` owns `_package_crate`, `_publish_crate`,
`_PublicationPipelineState`, and `dispatch_publication`.

`_package_crate` receives the crate, publication state and runner. It returns a
`_PhaseCompletion` carrying a `PhaseResult`. A matching registry archive makes
`settle_published` return `PublishedDecision.SKIP`, which the package phase
records as `PhaseResult.ALREADY_PUBLISHED`. Otherwise the phase runs
`cargo package` in the staged crate root and returns its result.
`_publish_crate` receives that `PhaseResult` with the crate, state and runner.

The dry-run pipeline collects decisions by crate during the packaging phase and
passes them into the publish phase. The live pipeline passes each crate's
decision directly between the two steps before it proceeds to the next crate.

`_PublicationPipelineState` carries only publish-domain state: the resolved
`PublishPlan`, the `PublishPreparation`, and `_PublishExecutionOptions`.
Infrastructure stays at the call boundary: `_CommandRunner` is passed directly
to each pipeline/helper function rather than being bundled into the state.

`dispatch_publication` selects the live or dry-run pipeline and delegates
accordingly. It is the sole branch that decides between the interleaved
per-crate flow and the historical two-phase batch flow, keeping `run()` free of
that decision.

`lading.cli` loads the optional `cmd_mox` command-runner module with
`importlib.import_module("cmd_mox.command_runner")`. Keeping the module in an
`object | None` variable avoids relying on
`from cmd_mox import ...  # type: ignore` when the package is absent, and it
prevents conflicting type declarations when `cmd_mox` is present in the type
checker environment.

## YAML lint

`make lint` runs `make yamllint` and `make actionlint` as prerequisites.
`make yamllint` runs `yamllint --strict` over every tracked `.yml` and `.yaml`
file, reading `.yamllint.yml`, which extends the estate base
`.yamllint-estate.yml` (a verbatim copy of the concordat canon; do not edit
it). The base ignores Helm chart templates (`**/charts/**/templates/`), so a
tracked file there is passed to yamllint but not checked, and a local `ignore`
in `.yamllint.yml` replaces that entry rather than adding to it. Run it from
the repository root, because yamllint resolves `extends` against the current
directory. `make actionlint` checks the GitHub Actions workflows, accepting the
runner labels in `.github/actionlint.yaml`, and runs ShellCheck over their
`run:` scripts when it is on `PATH`.

Install the tools locally at the versions CI uses:
`uv tool install yamllint==1.38.0`, and the `actionlint` 1.7.12 and
`shellcheck` 0.11.0 release binaries (a package manager's builds can differ and
change what the lint reports). CI installs the same pinned versions with the
`install-yaml-lint` action of `leynos/shared-actions` before it runs
`make lint`. The `YAMLLINT` and `ACTIONLINT` variables name the commands when
they are not on `PATH`.

## Running uv through the helper

Every `uv` call in the Makefile goes through `scripts/uv_gate.py`, a copy of
the helper in
[shared-actions](https://github.com/leynos/shared-actions/tree/main/uv_gate),
with two exceptions, which do not use the helper: the spelling baseline
requires typos-config-builder at a release tag to be called directly; and
`uv build` builds release artefacts in its own environment. The helper cleans
the environment, uses the global uv cache, runs offline first, and goes online
at most once, only when uv proves a cache entry, a managed Python or a Git
source is missing. The copy is vendored byte for byte and is never edited in
place: the concordat `uv-gate-baseline` rule audits its digest, so the
repository's file-length and scripting-stack conventions do not apply to it,
and Ruff excludes it. `make prepare` installs the locked environment, and every
gate that runs the project depends on it. A caller's `UV=/path/to/uv` is
honoured by putting that uv's directory on `PATH`, so the executable must be
named `uv`. A Git-sourced tool that is not cached yet needs uv 0.11.28 or
newer; with an older uv, running the tool once with `uvx` warms the cache.
`uv.lock` changes only through a manual `uv lock`; the gates never change it.
