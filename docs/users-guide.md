# Lading user guide

`lading` is a command-line tool for managing release workflows in Rust
workspaces. It can:

- Bump versions across the workspace (`Cargo.toml` files) and keep internal
  dependency requirements in sync.
- Update version references inside TOML code fences, and inside Cargo install
  command fences when configured, in Markdown documentation.
- Plan and execute publication (`cargo package` + `cargo publish`) in dependency
  order, with pre-flight `cargo check`/`cargo test` validation.

> **Breaking change in 0.1.0 — `--live` interleaving**
>
> Prior to 0.1.0, `lading publish --live` ran a two-phase pipeline: all
> crates were packaged before any were published. From 0.1.0 onwards the
> live pipeline is interleaved — each crate is packaged and published in
> turn before the next crate is processed. Dry-run mode retains the
> original two-phase order. Workspaces that relied on the old sequencing
> must adopt the new per-crate ordering; no configuration knob restores
> the prior behaviour.

The 0.1.0 release also changes workspace README adoption:

> **Breaking change in 0.1.0 — workspace README adoption**
>
> Prior to 0.1.0, `lading publish` copied the workspace `README.md` into
> crates that set `readme.workspace = true` while preparing the staged
> workspace. From 0.1.0 onwards, `lading bump` performs that adoption and
> rewrites relative Markdown links before publishing. Commit the adopted
> crate README files produced by `lading bump` before running `lading publish`;
> publish staging no longer creates or repairs those files.

## Where a publish stages the workspace

`lading publish` copies the workspace before packaging it, so packaging and
publication never read the working tree. The pre-flight is the exception: its
`cargo check` and `cargo test` run in the workspace root, before staging
begins, though into a throwaway target directory. The copy goes under the
system temporary directory, honouring `TMPDIR`, in a directory named
`lading-publish-*`. Set `TMPDIR` to put it somewhere else; there is no
command-line option for the location, and the programmatic
`PublishOptions.build_directory` is the only way to name one directly.

Staging omits `.git` by default, and `publish.stage_exclude` names anything
else to leave out. `target/`, virtual environments and tool caches are still
copied unless the configuration excludes them, and a populated `target/` can
make the copy tens of gigabytes. Staging time then tracks what happens to be in
the tree rather than the sources being packaged. Excluding `target/` is usually
the largest saving, but it is not the default because some workspaces package
artefacts from it: rstest-bdd, for example, stages packaged crates under
`target/published-gpui-e2e/` and patches crates.io names in its published-GPUI
end-to-end fixture manifest to point at them, so excluding `target/` breaks its
publish check.

The copy is removed when the publish ends: on success, on failure, on `Ctrl-C`,
and on `SIGTERM`. A `SIGKILL` cannot be handled, so that one case still leaves
the copy behind. Nothing else accumulates between runs.

Pass `--keep-staging` to retain it while debugging a staging problem. The
retained path is logged, and removing it is then a manual step:

<!-- tested-example: users-guide-example-01 -->

```bash
lading publish --keep-staging
```

`LADING_KEEP_STAGING=1` has the same effect.

### Staging exclusions

`publish.stage_exclude` is an array of glob patterns relative to the workspace
root. A pattern without `/` matches a file or directory name at any depth, so
the default `.git` removes every `.git` directory in the tree. A leading `**/`
makes the rest of the pattern match at any depth, including the workspace root,
so `**/venv` behaves exactly as `venv` does, and `**/crates/app/venv` also
matches `tools/crates/app/venv`. A pattern with `/` matches the whole
workspace-relative path, so `crates/app/venv` removes only that one directory
while leaving `venv` beside the workspace root alone. `*` can span `/` in an
anchored pattern, so `crates/*/venv` matches a virtual environment in any
nested crate. Only a leading `**/` is special: an interior `**` is an ordinary
`*` that still needs a separator on each side, so `crates/**/venv` matches
`crates/app/venv` but not `crates/venv`. A configured list replaces the default
rather than adding to it, and an explicit `stage_exclude = []` restores copying
everything.

Patterns are not gitignore entries. There is no `!` negation, a trailing `/` is
stripped rather than making the pattern directory-only, and a pattern must be
relative, use `/` separators, and contain no `.`, `..` or empty segments;
configuration that breaks those rules fails to load rather than silently
excluding nothing.

Staging refuses a pattern that would remove a manifest the publication needs:
the workspace `Cargo.toml` and the manifest of every planned crate, including
crates skipped by `publish = false` or `publish.exclude`. The error names the
pattern and the affected manifest, and it is raised before the copy starts, so
a typo does not first copy a large tree and then fail. A required manifest is
also checked through every symbolic link in its path, including a link in a
parent directory, and through each in-workspace target those links name, since
symlinks are preserved by default: a pattern that prunes any link on the way
would leave the staged manifest dangling. Patterns are filesystem paths, not
crate names; use `publish.exclude` to skip a crate from publication.

Because staging omits `.git` by default, the staged tree is not a Git checkout,
and `cargo package` selects files accordingly. It does not consult the
repository's `.gitignore` rules and writes no `.cargo_vcs_info.json` into the
package, so the published crate carries no source-commit provenance. When the
manifest does not set `include`, Cargo skips every dot-named entry; when it sets
`include`, Cargo packages each dot-named entry that the list names, so a
dot-named file the package needs must be listed there. Cargo also always
packages the file named by `license-file`, even when it is dot-named and
`include` does not name it. A file that Git ignores whose name does not start
with a dot is packaged unless the manifest's `include` or `exclude` list, or
`stage_exclude`, keeps it out. Without `include`, a Git-ignored settings file
is therefore packaged unless the manifest's `exclude` list keeps it out. To
exclude one, either narrow `include` so it omits the file, or remove it with
`stage_exclude`; audit such files in a publishable crate before relying on the
default. Setting `include` makes Cargo ignore `exclude` entirely, so preserve
the exclusion behaviour with negated patterns in the new list instead of
copying entries across: an existing `exclude = ["secret.env"]` becomes
`include = ["**", "!.*", "!secret.env"]`, where `!.*` keeps hidden files such as
`.env` out. Because the source checkout still applies Git-aware selection,
check the file list on the staged tree: run `lading publish --keep-staging` in
dry-run mode, which logs the retained path, and run `cargo package --list` in
that staged crate. To keep the old Git-aware selection, including gitignore
handling and VCS provenance, set `stage_exclude = []` when the workspace root
contains a `.git` directory. A workspace nested inside a parent repository
never receives the parent's `.git`, so the opt-out does not restore Git-aware
selection there. A live publish whose effective exclusions remove `.git` logs a
warning before it copies, because an upload cannot be undone: a yanked version
still holds the files it published. `--forbid-dirty` is unaffected either way:
it inspects the source workspace's Git status before staging begins.

## Reclaiming space from earlier versions

Releases before this one never removed the staged copy, so a host that has been
publishing for a while holds one directory per run. `lading clean` finds them
and reports what removing them would reclaim:

<!-- tested-example: users-guide-example-02 -->

```bash
lading clean
```

It deletes nothing unless asked:

<!-- tested-example: users-guide-example-03 -->

```bash
lading clean --remove
```

Use `--location` to search somewhere other than the system temporary directory,
for example when past runs had a different `TMPDIR`.

The scope is deliberately narrow, because the command deletes. It considers
only the immediate children of the directory it searches, only those whose
names begin with `lading-publish-`, and only real directories: a symbolic link
with a matching name is never followed, so nothing outside that directory can
be reached.

A staging copy belonging to a running publish looks exactly like one that was
abandoned, so each copy carries a claim: a `.lading-staging-lock` file that the
publish holds open and locked for as long as it owns the copy. `lading clean`
tries to take that lock just before deleting a copy and leaves the copy alone
if it cannot, reporting it as skipped and naming it. The operating system drops
a lock when the process holding it ends, however it ends, so a copy left by an
interrupted publish is swept on the next run rather than being protected
forever.

Copies left by releases before this one have no such file and are removed
normally.

The claim is advisory. Deleting the lock file by hand, or removing the copy with
`rm -rf` rather than with `lading clean`, defeats the protection and can take
a copy a publish is still using.

A `--remove` that cannot delete one copy carries on with the rest. The failure
is logged, and the summary counts the copies removed against the copies found,
lists the ones a running publish still holds separately from the ones whose
removal failed, and names both. So a sweep that met a permission error names
the directories still on disk rather than stopping at the first one. A search
directory that cannot be read at all is different: the command fails outright
rather than reporting an empty sweep because an empty report would describe a
directory as clear when nothing in it had been looked at.

## Programmatic publish staging

Programmatic callers should use the staging context manager from
`lading.commands.publish_staging` and pass a publication plan with options as a
keyword argument:

<!-- tested-example: users-guide-example-04 -->

```python
from lading.commands.publish_staging import staged_workspace

with staged_workspace(plan, options=options) as staged:
    staged.staging_root  # the staged tree exists for the body of this block
print(staged.removed)  # True, False, or None if no removal was asked for
```

The block yields a `StagedWorkspace`, which carries the staged tree as
`staging_root` and, once the block has ended, what became of it. `removed` is
`True` when the tree was deleted, `False` when the deletion was attempted and
failed, and `None` when cleanup was not requested; `retained` is the same
answer as a single boolean, and is what the publish summary uses to decide
whether to mark the path `(removed)`. Read either only after the block, since
the removal happens as it exits.

The tree is removed when the block ends, including when the body raises or is
interrupted.
`prepare_workspace(plan, *, options=None, stage_exclude=(".git",))` remains for
callers that cannot express that scope; its cleanup runs from `atexit`, which a
terminated process never reaches, so prefer the context manager.

Both functions take the keyword-only `stage_exclude`, which defaults to
`(".git",)` and follows the pattern rules described in
[Staging exclusions](#staging-exclusions). Pass `stage_exclude=()` to copy
`.git` again and keep Git-aware file selection when the workspace root holds
it, or pass other patterns to trim more of the workspace.

Both also take a keyword-only `telemetry` argument, a
`StagingTelemetry(clock=..., recorder=...)` value object from
`lading.commands.publish_staging_telemetry`. Its `clock` supplies the start and
end times used for the duration and defaults to `time.perf_counter`. Its
`recorder` is a `StageRecorder` whose `record(*, outcome, duration_seconds)`
method receives the finished attempt, defaulting to the process metric summary.
Pass `telemetry=StagingTelemetry(recorder=my_recorder)` to observe staging
without reading the global registry. A telemetry failure is logged and ignored:
it never fails a staging or replaces a staging error.

The `workspace` argument accepted by older releases is no longer part of the
contract; the plan supplies the workspace root. When no
`options.build_directory` is supplied, cleanup removes the entire automatically
created build directory. With a caller-supplied build directory, cleanup
removes only the staged workspace root and preserves the caller's other files.

> **Migration note:** `options.cleanup` now defaults to `True`. Callers that
> relied on the previous `False` default to inspect the staged tree after
> `prepare_workspace` returns must pass `cleanup=False` explicitly, which also
> logs where the tree was left. Callers that never set it were leaking a copy
> of the workspace on every run and need no change.
>
> **Migration note for the next minor release:** Update imports from
> `lading.commands.publish` to `lading.commands.publish_staging`, remove the
> obsolete workspace argument, and pass `options` by keyword.

## Programmatic workspace model

Programmatic callers reach workspace crates through `lading.workspace`, which
re-exports `WorkspaceCrate`, `WorkspaceDependency`, and `WorkspaceGraph`.

> **Migration note:** `WorkspaceCrate` no longer carries an `id` field. Read
> `crate.name` and `crate.version` instead, both of which remain, and omit the
> `id` keyword argument when constructing a crate. The cargo package id is
> still recorded where it describes a dependency edge:
> `WorkspaceDependency.package_id` carries the `packages[].id` value that
> `cargo metadata` reports for the dependency target.

<!-- tested-example: users-guide-example-05 -->

```python
from pathlib import Path

from lading.workspace import WorkspaceCrate

# Before: `id` was a required keyword argument.
# WorkspaceCrate(id=package_id, name="alpha", version="0.1.0", ...)

# After: the same crate is addressed by name and version.
crate = WorkspaceCrate(
    name="alpha",
    version="0.1.0",
    manifest_path=Path("crates/alpha/Cargo.toml"),
    root_path=Path("crates/alpha"),
    publish=True,
    readme_is_workspace=False,
    dependencies=(),
)
label = f"{crate.name} {crate.version}"  # replaces the removed `crate.id`
```

## Installation

### Supported Python versions

Lading requires CPython 3.14 or later. The requirement is declared in the
package metadata as `requires-python = ">=3.14"`, so `pip` refuses to install a
wheel into an older interpreter rather than installing one that cannot run:

<!-- tested-example: users-guide-example-06 -->

```console
$ python3.13 -m pip install lading-0.3.1-py3-none-any.whl
ERROR: Package 'lading' requires a different Python: 3.13.x not in '>=3.14'
```

No wheel is published for an older interpreter, and the release workflow builds
the wheel under 3.14, so a download that succeeds is one this version supports.
The previous release supported 3.13; if you are still on 3.13, either upgrade
the interpreter or stay on the version you already have installed. The wheels
tagged before the change keep working there: nothing in the earlier releases is
retroactively affected, and the floor applies only to releases made from this
version onwards.

The floor is not only a packaging choice. The lint and typecheck gateways
evaluate the source against 3.14 semantics, and the toolchain is pinned to a
3.14 interpreter, so a lower floor would advertise support for a language
version nothing in the project is checked against.

### Install from PyPI

Install the latest published release from PyPI:

<!-- tested-example: users-guide-example-07 -->

```bash
python -m pip install lading
```

To select a particular release, pin its version:

<!-- tested-example: users-guide-example-08 -->

```bash
python -m pip install lading==0.2.0
```

The existing 0.2.0 release is available on PyPI. The sdist-and-wheel release
process described here applies to later tags, beginning with 0.4.0 after its
cuprum release gate is met.

Tagged releases publish a source distribution and every pure-Python wheel to
PyPI. The release job builds the wheel from the sdist, so the source archive is
also checked on every build.

### Install from a GitHub release

GitHub Releases remain available for direct downloads. Download the wheel and
sdist from the matching
[GitHub release](https://github.com/leynos/lading/releases), then install the
wheel:

<!-- tested-example: users-guide-example-09 -->

```bash
gh release download v0.3.1 --pattern '*.whl' --pattern '*.tar.gz'
python -m pip install lading-*.whl
```

A visible release contains one sdist and every wheel from its build. The
release stays a draft until PyPI publication succeeds and all missing files
have been attached. If the GitHub upload fails, rerunning the same tag skips
files already attached and retries the remaining ones.

### Install from a wheel (recommended for internal distribution)

Build a wheel from the repository, then install it:

<!-- tested-example: users-guide-example-10 -->

```bash
make build-release
python -m pip install dist/*.whl
```

### Install for development (using uv)

Create a development environment and run `lading` via `uv`:

<!-- tested-example: users-guide-example-11 -->

```bash
make build
uv run lading --help
```

Lading currently depends on the Cuprum 0.2.0 beta, pinned exactly as
`cuprum==0.2.0b2`. An environment that already pins a different Cuprum will
refuse to resolve against this requirement and must be reconciled first.

The pin is declared in the project's own dependencies, so it is not limited to
the development environment: **a wheel built from this tree records
`cuprum==0.2.0b2` as a requirement**, and installing that wheel pulls the beta
into the target environment. An exact `==` pin on a pre-release is deliberate —
it keeps every install, however it was made, on the version this tree was
validated against.

Wheels from releases tagged before this change declare the older
`cuprum>=0.1.0` range instead; `v0.3.1` is the most recent of those. No further
final release is tagged while the pin names a pre-release, so no final wheel
carries the beta. A pre-release tag, such as the `0.4.0b1` tag that first
carries the bump confinement change, does pin the beta: installing a
pre-release is how a consumer adopts that change before cuprum 0.2.0 final
exists. That release gate is a procedure rather than an automated check, as
recorded in
[ADR-006](adrs/adr-0006-align-cuprum-selection-across-dependency-paths.md). See
[Changing the cuprum version](developers-guide.md#changing-the-cuprum-version)
for the maintainer procedure.

## Tutorial

This tutorial assumes a Rust workspace with a root `Cargo.toml` and one or more
member crates.

### 1. Create `lading.toml`

Create a minimal configuration file at the workspace root:

<!-- tested-example: users-guide-example-12 -->

```toml
[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
command_languages = ["console", "sh", "bash", "shell"]
exclude = ["docs/*-migration-guide.md"]

[publish]
strip_patches = "per-crate"
```

`lading.toml` can be omitted entirely. When absent, `lading` uses the defaults
documented in the configuration reference below. The optional `exclude` list
subtracts files from the documentation pass after `globs` expands, so the
example keeps immediate migration guides at their published versions while
`docs/**/*.md` still selects newly added documentation.

### 2. Bump versions

To update the workspace and member crate manifests to `1.2.3`:

<!-- tested-example: users-guide-example-13 -->

```bash
lading bump 1.2.3
```

A member crate that inherits its version, written as `version.workspace = true`
or `version = { workspace = true }`, keeps that declaration.
`[workspace.package].version` is the only place the bump writes for such a
crate, so its manifest is not rewritten for the version and is listed as
updated only when something else in it changes, such as an internal dependency
requirement. A literal `version` string is rewritten as usual. Earlier releases
replaced the inherited declaration with a literal version; restore
`version.workspace = true` by hand in any manifest affected.

To preview changes without writing any files:

<!-- tested-example: users-guide-example-14 -->

```bash
lading bump 1.2.3 --dry-run
```

To see what a dry run would change inside each documentation file, add
`--diff`. It requires `--dry-run` and appends a unified diff per changed file
to the summary:

<!-- tested-example: bump-documentation-diff -->
````console
$ lading bump 1.2.3 --dry-run --diff
Dry run; would update version to 1.2.3 in 1 manifest(s) and 1 documentation file(s):
- Cargo.toml
- README.md (documentation)

Documentation diff:
--- a/README.md
+++ b/README.md
@@ -1,4 +1,4 @@
 ```toml
 [dependencies]
-alpha = "0.1.0"
+alpha = "1.2.3"
 ```
````

The diff covers the documentation stage only. Manifests, transposed README
files, and lockfiles are still listed but not diffed. A write that normalizes
CRLF line endings to LF carries a notice under the file header, and a line
without a final newline is followed by `\ No newline at end of file`. The
output is intended for humans: it resembles a unified diff but is not
guaranteed to be accepted by `git apply`.

The diff reports the rewrite; it does not change it. The unrelated `[package]`
insertion reported as [#368](https://github.com/leynos/lading/issues/368) is
fixed in this release: a fence's package version changes only when its
`[package].name` names a bumped crate. Dependency requirements are rewritten
independently, so a fence without a matching package name can still change. The
diff still shows every change the rewrite makes.

A later stage can rewrite a path the documentation stage also touched: a crate
README adopted through workspace transposition is copied after the
documentation rewrite. When that replacement keeps a write, the diff's added
lines describe the final text the plan writes for that path. Diagnostics from
`cargo metadata` and lockfile discovery remain on stderr and may appear before
the summary when a terminal merges both streams.

`--diff` requires `--dry-run`. A live run rejects the flag with
`--diff requires --dry-run` and modifies no files.

When neither a TOML fence nor a configured Cargo command needed rewriting, the
diff section says what the pass checked:

```console
Documentation diff:
No TOML fence or Cargo command needed updating in 2 documentation file(s).
```

### References the documentation pass leaves behind

The rewrite is deliberately narrow: it edits TOML fences and, when
`command_languages` is configured, Cargo commands. Release URLs, prose, and
YAML or JSON snippets are left alone, because some of them record history that
must not move. To keep that decision visible, every bump lists the surviving
references to the previous version, in live and dry runs alike:

```console
$ lading bump 0.1.0 --dry-run
Dry run; would update version to 0.1.0 in 1 manifest(s):
- Cargo.toml

Remaining references to 0.1.0-beta4 (review by hand):
- README.md:3
- README.md:5
- docs/users-guide.md:88
```

A previous version is the version a non-excluded workspace crate recorded
before the bump, without the target. The report matches it as a whole token, so
`1.0.1` and `1.0.0-rc1` are not mistaken for `1.0.0`, and a `v` or `V` release
prefix is accepted. A token that is part of a longer word or tag is not
matched, so a URL ending in `crate-v1.0.0` is left out unless the matched token
stands alone. Each line is reported once per version it names. Line numbers
describe the documentation pass's own proposal. A later stage that replaces the
same file, such as a transposed crate README, can shift those lines or remove
the text they pointed at, and the `--diff` output then shows the final planned
text instead. The advisory therefore always describes the documentation pass's
proposal rather than the file's final contents.

To acknowledge a reference the release should not change, put
`<!-- lading: no-bump -->` on the line itself. A marker that stands alone on
its own line also acknowledges the line directly below it, which matches how
the fence convention is written. A marker after prose on a shared line
acknowledges only that line, not the next one. A marker above a fenced block
acknowledges the whole fence. An acknowledged line is never reported. This is
the same marker that protects a TOML fence from rewriting; see
[Keep historical examples at their published versions](#keep-historical-examples-at-their-published-versions).

A bump that finds nothing left to change still states what it examined:

```console
$ lading bump 1.2.3
No manifest changes required; all versions already 1.2.3. Documentation pass
checked 2 file(s); lockfile regeneration skipped because no manifest changed.
```

The lockfile clause reports what the lockfile stage did:
`skipped because no manifest changed` when regeneration is enabled but nothing
moved, `disabled` when configuration or a flag turned it off, and
`reported destinations` when it ran. The documentation clause is omitted when
no documentation file was selected.

After updating manifest versions, `lading bump` automatically refreshes any
git-tracked `Cargo.lock` files (excluding those under `target/`) that have an
adjacent `Cargo.toml`, plus any additional manifests listed in
`bump.lockfile_manifests` for lockfiles that git does not track or for nested
lockfiles when the workspace is outside a Git repository. A tracked lockfile
that sits beside a workspace **member** is discovered too, but Cargo reports
the outer workspace root for that manifest, so the member's own file is not the
lockfile Cargo writes. When lockfile regeneration is enabled and the run
changes a manifest, `lading bump` lists such a file in the result body without
refreshing it, annotated as not regenerated, to say which lockfile Cargo reads
instead. A committed snapshot beside a member is therefore never left stale
without comment. The report covers git-discovered files only; a member manifest
listed in `bump.lockfile_manifests` is an explicit request and is not reported
this way. `--no-rebuild-lockfiles`, and a run that changes no manifest, plan no
lockfiles and report no such files. The result header counts each changed
category, e.g. "N manifest(s)", "N documentation file(s)", "N readme file(s)",
"N lockfile(s)", joined with Oxford-comma grammar; a not-regenerated file does
not count as a changed lockfile. In the per-file body list, manifest paths
carry no suffix; the other categories carry a parenthetical suffix:
`(documentation)` for Markdown docs whose TOML code fences were updated,
`(readme)` for crate READMEs adopted from the workspace README, and
`(lockfile)` for regenerated `Cargo.lock` files. In dry-run mode, every file is
listed, but none are modified (lockfile discovery still runs `git ls-files`,
which is read-only).

Where a member crate sets `readme.workspace = true`, `lading bump` also adopts
the workspace `README.md` into that crate's directory and rewrites relative
Markdown links so they still resolve from the crate directory. Such adopted
READMEs appear in the output with the `(readme)` suffix described above.
`lading publish` then names each adopted copy in the staged manifest; see
[The README crates.io renders](#the-readme-cratesio-renders).

The `../` prefixes lengthen lines, so an adopted README can break a Markdown
line-length rule that the workspace README passes. Reformatting the copy by
hand does not last, because the next bump finds that it differs and overwrites
it. Configure a formatter to have lading produce the formatted copy itself:

<!-- tested-example: users-guide-readme-format-command -->

```toml
[bump.readme]
format_command = ["mdtablefix", "--in-place", "--wrap", "--renumber", "--breaks", "--ellipsis", "--fences"]
```

For each adopted README, lading rewrites the links, writes the result to a
temporary file, runs the command with that file's path appended, and compares
the formatted text with the crate's README. A copy that is already formatted is
left alone, so a repeated bump changes nothing. See
[`[bump.readme]`](#bumpreadme) for the rules the command must follow.

If `bump.documentation.globs` is configured, `lading` also searches those
Markdown files for TOML code fences and updates version values that refer to
workspace crates. Package versions follow a narrower rule than manifest
versions: a fence's `[package].version` is replaced only when `[package].name`
names a bumped, non-excluded crate and the existing value is a string. The pass
never inserts a `version` key, leaves `version.workspace = true`, an inline
`version = { workspace = true }`, and any other non-string value unchanged, and
does not re-version an unrelated example manifest.
`[workspace.package].version` follows the same gate, so a fence that documents
a virtual workspace root without a `[package].name` keeps its
`[workspace.package].version`; dependency requirements in that fence can still
move. Dependency requirements in `dependencies`, `dev-dependencies`, and
`build-dependencies` are rewritten independently of this gate.

A rewrite visits every location a reader is told to declare a dependency:

- the top-level `[dependencies]`, `[dev-dependencies]`, and
  `[build-dependencies]` tables;
- their `[workspace.dependencies]`, `[workspace.dev-dependencies]`, and
  `[workspace.build-dependencies]` counterparts;
- every `[target.<spec>.dependencies]` table whose selector sits directly under
  `target`, in each of the three section variants. The selector may be quoted
  (`[target.'cfg(unix)'.dependencies]`), double-quoted
  (`[target."cfg(windows)".dependencies]`), or a bare triple
  (`[target.x86_64-unknown-linux-gnu.dependencies]`).

The first two groups match what the manifest pass rewrites. For workspace and
member manifests, target tables are documentation-only: the standard manifest
pass leaves a target-specific table inside those `Cargo.toml` files unchanged.
A configured non-member rewrite (`[[bump.manifest_rewrites]]`) does visit
target-specific tables in the manifests it selects.

Only an identified entry's `version` requirement is rewritten; a requirement
operator such as `^` or `~` is preserved. Entries whose identity is not a bump
target are left untouched. Identity is described below.

A fence can also show a location this pass cannot reach. That location is left
unchanged and no error is reported, while any supported location in the same
fence is still rewritten:

- `target` given as an inline table (`target = { ... }`) or as a string;
- `[target]` with an inline selector value, such as
  `'cfg(unix)' = { dependencies = { ... } }`;
- a dependency table nested below one selector level, such as
  `[target.'cfg(unix)'.nested.dependencies]`;
- a dependency *section* written as an inline table, such as
  `[target.'cfg(unix)']` followed by `dependencies = { alpha = "1.0.0" }`. An
  inline dependency *entry* such as `alpha = { version = "1.0.0" }` is
  supported and rewritten. A dependency entry whose sub-table is reopened after
  another header is also supported and rewritten in place.

An out-of-order `target` header is not a limit: a `[target]` line written after
its selectors is still traversed.

Target-specific tables inside a workspace or member `Cargo.toml` are not
rewritten by the standard manifest pass; only their documentation counterparts
are. Where the same dependency is also declared in an unconditional section of
that manifest, the bump rewrites that entry. A dependency declared only for a
target keeps its version in the member manifest and must be edited by hand.

For example, a guide may show a downstream application alongside the library's
own usage. Bumping the library to `1.2.3` leaves this snippet at its own
version, while a separate `[dependencies]` snippet that requires the library
still moves to `1.2.3`:

<!-- tested-example: bump-docs-downstream-package -->
```toml
[package]
name = "my-app"
version = "0.1.0"
```

A documented dependency is identified by its `package` field when that field is
present, and by its key when the field is absent. This matches how the manifest
pass resolves a dependency, so a renamed dependency is bumped under either
spelling. First, an alias that renames the package:

```toml
[dependencies]
config_layer = { package = "ortho_config", version = "0.9.0" }  # bumped
```

Second, the same dependency under its package name (a separate manifest, since
Cargo rejects two dependencies on the same package):

```toml
[dependencies]
ortho_config = "0.9.0"  # bumped
```

A `package` field that is present but empty, or that is not a string, makes the
entry unidentifiable: `lading` leaves it untouched rather than falling back to
the key. A key that shares a workspace crate's name while renaming another
package is not rewritten unless that other package is itself being bumped.

The identity rule applies at every location the pass visits: the top-level
tables, their `[workspace.*]` counterparts, and the `[target.<spec>.*]` tables.

When upgrading from a release that matched dependency keys only, re-run
`lading bump` with `--dry-run` and review the documentation files it reports:
TOML fences that previously kept a stale alias now change, and fences whose key
happened to match a bumped crate but renamed a different package no longer do.

#### Cargo install command rewriting

`[bump.documentation]` scans TOML fences by default. Installation instructions
are also written as shell commands, so `command_languages` opts fence languages
such as `console`, `sh`, `bash`, or `shell` into a second pass. When the option
is set, `lading bump` rewrites the version in these commands inside matching
fences:

<!-- tested-example: users-guide-command-rewrite -->

```console
cargo add alpha@1.0.0
cargo install alpha --version 1.0.0
cargo binstall alpha@1.0.0
```

A bump to `1.2.3` produces `cargo add alpha@1.2.3`,
`cargo install alpha --version 1.2.3`, and `cargo binstall alpha@1.2.3`. Only
crates that the bump updates are changed; excluded crates and unrelated
packages keep their versions.

The pass recognizes an optional `$` prompt, `cargo`, an optional `+toolchain`
selector, and the `add`, `install`, or `binstall` subcommand. It edits only the
version substring, leaving quoting, whitespace, comments, and line
continuations intact. A fence containing a here-document (`<<`) or a command
substitution (`$(...)` or backticks) is left unchanged, because its body is
literal data or runs in a nested shell. Two version forms are rewritten:

- `<crate>@<version>` on a positional crate specification, for an exact
  non-excluded target crate;
- `--version <version>` or `--vers <version>` when the command has exactly one
  positional crate, that crate is a target, and it has no attached `@version`.

Positional arguments after `--` still count towards the single-positional rule,
but are never rewritten themselves. Redirection operators and their operands
are excluded from crate classification.

A value is skipped when it contains no digit, a comma, whitespace, shell
expansion syntax, grouping parentheses, or a redirection inside one quoted
token, so `latest`, `*`, compound ranges such as `>=1, <2`,
`${VERSION:-1.0.0}`, and `'alpha@1.0.0<install.log'` stay unchanged. An unquoted
`<` or `>` is read as shell redirection, so a comparator requirement such as
`>=1` must be quoted as `'>=1'` to be rewritten. A requirement operator such as
`^`, `~`, or `=` is preserved. The pass does not recognize
`--version=<version>`, the standalone `cargo-binstall` executable,
environment-variable prefixes such as `CARGO_TERM_COLOR=always cargo add`, or
`sudo`; those commands keep their versions. Changed command fences keep their
original blank lines before the closing fence; TOML fences keep their existing
reconstruction, which drops such blank lines. A changed fence is otherwise
re-rendered by the shared Markdown scanner: body lines use the opening fence's
line ending, and an unclosed fence gains a closing fence. Dry-run reporting and
the `(documentation)` suffix are the same as for TOML fences.

#### Keep historical examples at their published versions

Some documents must stay in the documentation pass while individual snippets
keep an older version. A migration guide is the common case: its "before" fence
records the version a reader is migrating from, and rewriting it would destroy
the example.

Add an `exclude` list to subtract whole files after `globs` expands:

<!-- tested-example: bump-docs-exclude-config -->

```toml
[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
exclude = ["docs/*-migration-guide.md"]
```

`exclude` uses the same glob syntax and confined, non-following expansion as
`globs`. An unmatched pattern is a no-op, and a pattern that names only a
directory excludes nothing beneath it: use `docs/archive/**/*.md` rather than
`docs/archive` to exclude a tree.

To keep a single fence instead of a whole file, put the marker below in a
comment immediately before the fence; a blank line between the comment and the
fence is allowed:

<!-- tested-example: bump-docs-no-bump-fence -->

````markdown
<!-- lading: no-bump -->
<!-- tested-example: migration-before -->
```toml
[dependencies]
ortho_config = "0.9.0"
```
````

The marker is associated through the run of HTML comments directly before the
fence at the same nesting level. Prose, a heading, other HTML, another fence,
or a list or block-quote boundary breaks the association. Put
`<!-- lading: no-bump -->` first and the `tested-example` comment second, next
to the fence, so the fence keeps its documentation marker. The marker is
case-sensitive and tolerates whitespace inside the comment.

A protected TOML fence keeps its marker, indentation, closing fence, and final
newline. Like any documentation rewrite, the file is written with LF line
endings when the original used CRLF, and the dry-run diff discloses that
change. A file whose only fences are protected is not written and does not
appear in the bump summary. Both controls affect documentation rewriting only.
Workspace README adoption still copies the workspace `README.md` to every crate
that sets `readme.workspace = true`, and a protected fence in that README is
copied in its original form.

The marker also acknowledges a reference in the
[remaining-references report](#references-the-documentation-pass-leaves-behind):
a protected fence's body lines are never listed, a marker on a line
acknowledges that line, and a marker standing alone on its own line
acknowledges the line directly below it. A marker placed after prose on a
shared line acknowledges only that line.

`exclude` and the marker were introduced in lading 0.5.0. Earlier releases
reject `exclude` as an unknown `bump.documentation` key, so a workspace that
must run an older lading keeps whole files out of its globs instead.

#### Confinement preflight

Before writing anything, `lading bump` builds and validates the complete write
plan: the workspace manifest, every member manifest, configured documentation,
and adopted README destinations. When lockfile regeneration is enabled, the
plan also validates lockfile manifests and destinations, even when no manifest
changes and regeneration will therefore be skipped; `--no-rebuild-lockfiles`
leaves configured lockfile entries unvalidated because the run will not touch
them. Discovery runs `cargo metadata --no-deps`, which reports workspace
members without resolving dependencies; a missing or stale `Cargo.lock` is left
untouched.

The member and exclusion patterns in the root manifest are validated lexically.
Absolute, rooted, drive-qualified, UNC, and parent-traversing patterns are
rejected under both POSIX and Windows spellings. Member patterns are then
expanded without following symlinks. A literal member that does not exist, a
glob that matches nothing, or a matched directory without a regular
`Cargo.toml` fails the run and names the pattern. A documentation glob that
matches nothing is a no-op, and a directory matched by a documentation glob is
ignored. An exclusion is a literal path prefix, not a glob: Cargo does not
expand wildcards in `[workspace].exclude`, so an exclusion that names no
directory simply filters nothing.

Within the workspace, every path component below the canonical root is
inspected with `lstat` before anything is resolved. Symlinked ancestors, final
symlinks, dangling links, in-workspace symlink aliases, junctions, and
non-regular targets are rejected. Existing regular-file targets with more than
one hard link are rejected even when every link is inside the workspace,
because a write through one name would leave the other names stale. An intended
new file, such as an adopted crate README, is accepted only when every parent
directory is a real directory. Canonical containment is proved as an
independent second check. A workspace reached through a symlink in the root's
own ancestry remains valid.

A selected documentation file that cannot be read or decoded is a preflight
error rather than a warning-skip.

When a rejected write plan is detected, the command exits with status 1, writes
`Preflight error: <detail>` to stderr naming the rejected input, and leaves
every intended target and any external file unchanged. A missing workspace
README for crates that adopt it is a rejected plan too, so it produces the same
`Preflight error:` diagnostic rather than a separate message. Validation
completes before the first write. Each file Lading writes is replaced
atomically, but the command does not roll back writes after an actual execution
failure, and it does not defend against a concurrent process changing paths
between validation and writing. This atomicity covers Lading's own writes only:
Cargo truncates `Cargo.lock` before writing new contents, so a failure during
`cargo update` can leave that file empty or partial. When lockfile regeneration
is enabled, `CARGO_RESOLVER_LOCKFILE_PATH` must be unset, and no Cargo
configuration file Cargo would read may set `resolver.lockfile-path`, including
through that configuration's `include` entries; either route is rejected
because Cargo would write a lockfile the plan did not validate. Unset the
variable, or remove the setting from the reported configuration file, before
bumping. `--no-rebuild-lockfiles` neither plans lockfiles nor checks either
route.

Configured lockfile manifests are resolved to the effective workspace root that
Cargo reports. A member manifest therefore contributes the outer workspace
`Cargo.lock`, while a nested standalone workspace contributes its own adjacent
lockfile. Duplicate destinations are reported once. A configured member
manifest is an explicit request and is not reported as not-regenerated; only a
git-discovered lockfile is. A same-version rerun makes no manifest changes and
therefore does not regenerate lockfiles; repair a stale lockfile with
`cargo update --workspace --manifest-path <manifest>` instead. Run that command
from the workspace root, or pass an absolute manifest path, because a relative
path resolves against the shell's current directory.

#### Cargo configuration trust

`cargo metadata` and `cargo update` read Cargo configuration from the workspace
root and its ancestors, the `$CARGO_HOME` directory, and every file those files
pull in through `include`. Any of those files can replace a registry under
`[source]` or install a `credential-provider`, both of which run a command as
the invoking user. A planted `.cargo/config.toml` in an untrusted checkout
would therefore execute commands during a release. Write-target confinement
does not cover this, because the execution happens inside Cargo, not in a path
Lading writes.

By default `lading bump` refuses to load Cargo configuration it cannot vouch
for, and runs every bump-owned Cargo invocation with an isolated environment:

- A private `CARGO_HOME` and temporary directory outside the checkout, removed
  when the bump finishes. The original Cargo home is neither loaded nor copied.
- A `PATH` filtered of entries that resolve inside the workspace, so a checkout
  cannot supply a `cargo` shim, and none of the inherited Cargo, Rust wrapper,
  registry-token, or Git configuration variables. A local `CARGO_NET_OFFLINE`
  request is preserved.

Before the first Cargo launch, and again before every Cargo invocation, the run
validates Cargo's configuration sources. Without consent, any selected
workspace-root configuration file refuses the run, and any ancestor or system
(`/etc/cargo/config.toml`) configuration is refused outright. A file in the
ambient Cargo home does not itself cause a refusal: the confined run omits that
layer and uses a private home, so the original home's files are neither loaded
nor rejected. To load a reviewed workspace `.cargo/config.toml`, and the files
it includes inside the workspace, opt in:

```bash
lading bump 1.2.3 --trust-workspace-cargo-config
```

The flag trusts only the canonical workspace root's own configuration and its
in-workspace includes; ancestor and system configuration stay refused even with
it, while the ambient Cargo home is excluded by the private home. The decision
cannot be granted from `lading.toml` or an environment variable, because the
checkout must not authorize itself. The README formatter has its own flag,
`--trust-readme-formatter`, described under [`[bump.readme]`](#bumpreadme). The
run logs the decision, every approved file and which file included it (never
file contents), and re-reads each approved file before each Cargo launch, so an
edit mid-run is caught. A planned write that would modify an approved file, or
create a recorded optional include that was absent at the start, is rejected.

This is a Cargo configuration boundary, not an OS sandbox. Approved settings
may themselves run programs, a trusted installed toolchain is assumed, and a
concurrent process that rewrites a file between the check and Cargo's read is
not rolled back. If the workspace relies on an ambient registry or an
authenticated cache to resolve a lockfile, either commit the reviewed source
settings under `.cargo` and run with the flag, or run with
`--no-rebuild-lockfiles` and refresh the lockfile separately in a trusted
environment. `--no-rebuild-lockfiles` skips lockfile-specific validation, but
the workspace discovery it still performs goes through this same trust check.

Neither option clears a refused *ancestor* source on its own. If a directory
above the workspace (for example `~/projects/.cargo/config.toml` above
`~/projects/myrepo`) holds Cargo configuration, every mode refuses until that
source is removed or the bump runs from a checkout whose ancestry carries no
Cargo configuration; `--no-rebuild-lockfiles` still establishes trust before
discovery, and copying the settings into the workspace leaves the ancestor file
that refuses the run. A file only in the ambient Cargo home is different: it is
excluded by the private home rather than refused, so it needs no removal.

Migration note: the default refusal is a breaking change. The
[v0.6.0 migration guide](v0-6-0-migration-guide.md) lists the checklist and the
symptoms for a workspace that must opt in or relocate configuration.

### 3. Publish in dry-run mode

By default, `publish` runs `cargo publish --dry-run` so the packaging and
publish pipeline can be rehearsed without uploading crates. The rehearsal
inherits Cargo's index checks; see
[Dry-run limitations with unpublished workspace dependencies](#dry-run-limitations-with-unpublished-workspace-dependencies)
for the cases it cannot validate.

<!-- tested-example: users-guide-example-15 -->

```bash
lading publish
```

Before running `cargo check` and `cargo test`, `lading publish` validates that
all git-tracked `Cargo.lock` files are fresh under `--locked` mode. It probes
every tracked lockfile rather than stopping at the first stale one, so a single
run reports the whole workspace. If any lockfile is stale — for example after
manifest edits made without `lading bump`, or after a bump run with
`--no-rebuild-lockfiles` — the command exits with code 1 and lists each stale
lockfile alongside its own repair command:

<!-- tested-example: users-guide-example-16 -->

```plaintext
Tracked Cargo.lock files are stale after manifest version changes.
This can happen after manifest changes made without `lading bump`, or after
running `lading bump --no-rebuild-lockfiles`; repair each stale lockfile
directly:
- <path>/Cargo.lock
  cargo generate-lockfile --manifest-path <path>/Cargo.toml
- <nested>/Cargo.lock
  cargo generate-lockfile --manifest-path <nested>/Cargo.toml
```

Run each repair command, commit the updated lockfiles, then re-run
`lading publish`.

In a workspace that is not a Git repository, tracked-lockfile discovery cannot
run, so `lading publish` logs a warning and skips this freshness check rather
than failing. `lading bump` is not affected in the same way: it still
regenerates the lockfiles adjacent to the manifests listed in the `[bump]`
section's `lockfile_manifests` setting.

The `cargo metadata --locked` output that this probe reads is captured for
those diagnostics but never mirrored to the console: it is the whole metadata
document on one line, megabytes long for a large workspace, and echoing it
broke CI log capture for everything that followed.

#### Skipping a pre-flight the caller has already run

The pre-flight rebuilds and retests the whole workspace in a throwaway target
directory before anything is packaged. In a continuous-integration job that has
already run the same suite, that repeat dominates the step: on a warm cache it
accounted for 883 of the 936 seconds of a Linux publish step, while the
packaging and dry-run publish the step exists to prove took under a minute.

In `lading.toml`, set `skip = true` in the `[preflight]` table. Alternatively
pass `--skip-preflight`, or set `LADING_SKIP_PREFLIGHT=1`. Any of the three
suppresses the auxiliary builds, `cargo check`, and `cargo test`:

<!-- tested-example: users-guide-example-17 -->

```toml
[preflight]
skip = true
```

<!-- tested-example: users-guide-example-18 -->

```bash
lading publish --skip-preflight
```

The flag overrides the configuration in both directions, so
`--no-skip-preflight` reinstates the checks for one invocation.

The `Cargo.lock` freshness guard is unaffected: it costs one `cargo metadata`
call rather than a rebuild, and a stale lockfile would still produce a wrong
publication. The working-tree cleanliness guard also runs before the
pre-flight, independently of any skip, but its default depends on the mode. A
live publish forbids a dirty tree because an uploaded crate version cannot be
replaced and would not match any commit; a dry run allows one, where rehearsing
uncommitted work is useful. Pass `--forbid-dirty` to require a clean tree in
either mode, or `--no-forbid-dirty` to allow one in live mode. Every skipped
run logs one line naming whichever input asked for it: the setting, the flag,
the environment variable, or an in-process caller.

<!-- tested-example: users-guide-example-19 -->

```plaintext
INFO: Skipping the publish pre-flight auxiliary builds, cargo check and cargo
test at the request of the --skip-preflight command-line flag. The Cargo.lock
freshness check still ran.
```

Skip the pre-flight only when the same commit has already been checked. What
remains is `cargo package`'s own per-crate verification build, which compiles
each packaged crate from its `.crate` archive; nothing else checks the
workspace as a whole and no test runs at all.

To perform a real publish (no `--dry-run`), pass `--live`. A live publish from
a dirty working tree fails before the pre-flight and lists every dirty path
relative to the repository root, up to twenty entries followed by a remainder
count:

<!-- tested-example: users-guide-example-21 -->

```bash
lading publish --live
```

```plaintext
ERROR: Workspace has uncommitted changes; commit or stash them before
publishing, or use --no-forbid-dirty (PublishOptions(allow_dirty=True)) when
the dirty state is deliberate.
Dirty paths (relative to the repository root):
-  M Cargo.toml
- ?? notes and plans.txt
```

To require a clean working tree before publishing in either mode, pass
`--forbid-dirty`:

<!-- tested-example: users-guide-example-20 -->

```bash
lading publish --forbid-dirty
```

To allow a live publish from a dirty tree deliberately, pass
`--no-forbid-dirty`. Lading logs one WARNING and passes `--allow-dirty` to
`cargo package` and `cargo publish`, so the uploaded crate versions may not
match any commit or tag:

```bash
lading publish --live --no-forbid-dirty
```

```plaintext
WARNING: Live publish is allowed from a dirty working tree; Lading skips the
working-tree check and passes --allow-dirty to cargo. Uploaded crate versions
may not match any commit or tag.
```

The guard runs
`git status --porcelain=v1 -z --untracked-files=normal --ignore-submodules=none`
in the workspace root, once before the pre-flight and again after the
pre-flight and workspace discovery, immediately before staging copies the tree.
Those commands run in the live workspace and can rewrite a tracked file or
generate a lockfile. The explicit untracked mode overrides a
`status.showUntrackedFiles` preference that could otherwise hide an untracked
change, and `--ignore-submodules=none` overrides a `submodule.<name>.ignore`
setting that could hide modified submodule content. Inherited `GIT_DIR`,
`GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY`, and `GIT_COMMON_DIR`
values are removed so the guard cannot inspect a different repository. A
workspace that is not a Git repository fails a guarded publish with git's own
diagnostic, because there is no commit history against which to prove the tree
clean. Dry runs are unaffected unless `--forbid-dirty` is also passed.

Tracked files marked `assume-unchanged` or `skip-worktree` are verified against
their stage-zero index entry across the whole repository, because Git status
hides their changes. Content, file type, and existence are always compared, and
the owner-executable bit is compared when `core.fileMode` is enabled (the
default); a difference fails the publish, while a `skip-worktree` path absent
from the working tree is treated as a sparse-checkout entry and is not a
change. Initialized submodules are verified recursively; a clean flagged
gitlink is accepted. An index-flagged path whose name is not valid UTF-8 fails
closed because the guard cannot verify it safely. When a visible dirty path
contains bytes that are not valid UTF-8, lading also fails closed with a
message asking the operator to rename the path or opt out; it does not print
lossy replacement characters. A filename that literally contains U+FFFD is
indistinguishable through the string-based runner and also fails closed.

Before this release, `lading publish --live` allowed a dirty working tree by
default. Add `--no-forbid-dirty` to keep that behaviour, or commit or stash the
outstanding changes. When the dirty paths include untracked files, use
`git stash --include-untracked`; a plain `git stash` leaves them in place and
the guard still fails. See
[the 0.4.0 migration guide](v0-4-0-migration-guide.md#7-pass---no-forbid-dirty-when-a-live-release-must-run-from-a-dirty-tree).

Dry-run publishing packages every publishable crate first, then runs
`cargo publish --dry-run` for every crate. Live publishing follows
`publish.order` crate by crate: `cargo package`, then `cargo publish`, then the
next crate. This lets a later crate depend on a newly published earlier crate
in the same `--live` run. Live publishing is not transactional; if a later
crate fails, crates already uploaded to crates.io are not rolled back. Reruns
skip versions that are already present on crates.io and continue with the
remaining crates.

#### Registry credentials for a live publish

A live publish needs a registry token before its first `cargo publish`. Lading
checks that a token can be resolved before it runs the pre-flight, so a
misconfigured `CARGO_HOME` fails immediately instead of after the build,
staging, and packaging work. Lading first selects the credential provider Cargo
would use: a registry-specific `credential-provider` replaces
`registry.global-credential-providers`, and otherwise that global list is tried
from its end, with environment entries appended after the file-configured
entries. When the selected provider is `cargo:token`, the token sources are
checked in Cargo's order: `CARGO_REGISTRY_TOKEN` (or
`CARGO_REGISTRIES_<NAME>_TOKEN`), then `$CARGO_HOME/credentials.toml` (or the
legacy `credentials`), then Cargo configuration files. When no token is
resolvable, the command exits with code 1 and names every source it checked and
the effective `CARGO_HOME`:

<!-- tested-example: users-guide-example-39 -->

```plaintext
No Cargo registry credentials are available for: crates-io.

Registry crates-io:
  - environment variable CARGO_REGISTRY_TOKEN: absent
  - credentials file /cache/cargo/credentials.toml: absent
  - Cargo configuration files: absent
  Effective CARGO_HOME: /cache/cargo
  To authenticate, run `cargo login --registry crates-io`, set CARGO_REGISTRY_TOKEN, or add a token to /cache/cargo/credentials.toml.
```

A live publish that finds a token logs the source and never the token value:

<!-- tested-example: users-guide-example-40 -->

```plaintext
INFO: Registry credentials for crates-io: found in credentials file /cache/cargo/credentials.toml (CARGO_HOME: /cache/cargo)
```

A configured credential provider other than `cargo:token` may supply the token
without a plaintext file entry. Lading does not run an arbitrary provider
during the check; it logs that Cargo will invoke the provider by name and
continues. Both the string and array spellings of `credential-provider` and
`credential-alias` are understood, a `credential-alias` entry named by
`CARGO_CREDENTIAL_ALIAS_<NAME>` overrides the file value, and an alias that
would shadow one of Cargo's built-in providers is ignored, as Cargo ignores it.
A provider's arguments are never retained or logged. If a `cargo publish` still
reports `no token found`, the error appends a hint naming the `CARGO_HOME`
Cargo used, resolved against the staged crate directory, so the operator can
store the token where Cargo looks; Cargo's own message already names the
`cargo login` command for the registry it tried.

The token and provider are read under the registry name Cargo resolves from the
target's index URL. A `CARGO_REGISTRIES_<NAME>_INDEX` entry that matches the
URL takes precedence over the `registries.<name>.index` entries; Cargo falls
back to the file entries only when no environment entry matches. A token set
under the selected name authenticates the target, so
`CARGO_REGISTRIES_CI_INDEX` and `CARGO_REGISTRIES_CI_TOKEN` authenticate a
target published as `private` when both name the same index. Within the group
Cargo consults, two names sharing one URL is a Cargo error, so the check then
uses the publication name rather than guessing between them.

When a registry is missing for one crate but found for another, the failure
names the crate that needs repair, such as `Registry internal (crate beta):`,
and lists only that crate's sources. A sibling's success is not mixed into the
error; it is reported separately as `Credentials were found for: alpha`.

Configuration discovery follows Cargo's upward search for each publishable
crate, so a member-level `.cargo` file takes precedence over the workspace
root's, and the staging parent is read at lower precedence than the staged
workspace. Configuration that `publish.stage_exclude` omits from the staged
copy is ignored, because Cargo will not read it either. Set `CARGO_HOME` to an
absolute path when it is not the default `~/.cargo`: Cargo resolves a relative
`CARGO_HOME` against each command's working directory, so a relative value can
mean one directory to lading's pre-flight check and another to the staged
publish. Lading warns, records the result as indeterminate, and continues
rather than failing a publish whose staged home may hold the token.

Dry runs do not check credentials and record no `publish.credentials.check`
metric.

Each `cargo package` and `cargo publish` invocation streams its own output (the
`Compiling` lines from a verify build appear as cargo emits them) and reports
its `name@version`, position in the publish order, and elapsed time when it
succeeds, so an operator can tell which crate a run is on and a slow verify
build can be attributed to a crate:

<!-- tested-example: users-guide-example-22 -->

```plaintext
INFO: Running cargo package for crate alpha@0.1.0 (1/3)
INFO: Successfully packaged crate alpha@0.1.0 (1/3) in 84.2s
INFO: Running cargo publish --dry-run for crate alpha@0.1.0 (1/3)
INFO: Dry-run publish succeeded for crate alpha@0.1.0 (1/3) in 61.9s; registry unknown
```

The registry is reported only when Cargo's own success line names it. A live
publish therefore reports the observed target:

```plaintext
INFO: Successfully published crate ortho_l10n@0.10.0 to registry crates-io (1/5) in 3.8s
```

A dry run, an already-published skip, and a failure have no trustworthy
registry evidence, so those lines say `registry unknown` rather than assuming
`crates-io`:

```plaintext
WARNING: Crate alpha@0.1.0 is already published at registry unknown; skipping
ERROR: cargo publish failed for crate beta@0.1.0 (registry unknown) with exit code 1: ...
```

The same durations are recorded per crate and subcommand in the metrics summary
printed at exit (see [Observability](#observability)).

#### The end-of-run outcome summary

Every `lading publish` run ends with a summary that reports one outcome per
planned crate, including when the run fails or is interrupted. The summary is
logged at `INFO` on success and at `ERROR` on failure, before the
`Publish workflow completed successfully` line:

<!-- markdownlint-disable MD013 -->

<!-- tested-example: users-guide-example-36 -->

```plaintext
INFO: Publish outcome summary (dry-run): status=succeeded published=0 dry_run_ok=3 already_published=0 dry_run_downgraded=0 failed=0 not_attempted=0
INFO: Dry-run OK (3): alpha@0.1.0, beta@0.1.0, gamma@0.1.0
```

<!-- markdownlint-enable MD013 -->

Each non-empty outcome group is listed on its own line. Failed entries also
carry the registry label and the failure detail. Crates skipped by
`publish = false` or `publish.exclude` are listed separately and are not
outcomes:

<!-- markdownlint-disable MD013 -->

<!-- tested-example: users-guide-example-37 -->

```plaintext
ERROR: Publish outcome summary (live): status=failed published=1 dry_run_ok=0 already_published=0 dry_run_downgraded=0 failed=1 not_attempted=1
ERROR: Published (1): alpha@0.1.0
ERROR: Failed (1): beta@0.1.0 (registry unknown): cargo package failed for crate beta@0.1.0 (registry unknown) with exit code 1: ...
ERROR: Not attempted (1): gamma@0.1.0
INFO: Skipped (publish = false) (1): delta@0.1.0
```

<!-- markdownlint-enable MD013 -->

The outcomes are:

- `published`: a live publish succeeded.
- `dry_run_ok`: a dry-run publish succeeded.
- `already_published`: Cargo reported the version as already present.
- `dry_run_downgraded`: a dry-run phase hit an index miss that
  `--allow-unpublished-workspace-deps` tolerates.
- `failed`: a phase failed or was interrupted.
- `not_attempted`: no publish attempt was made. A dry-run crate that packaged
  before an earlier failure still has no publish attempt to classify, so it is
  `not_attempted` rather than a success.

The summary cannot be produced by `SIGTERM` or a hard termination, because the
process ends before the finalizer runs. A CLI workspace-discovery failure also
happens before the publish command starts, so it reports its own error and no
summary.

#### Writing the summary as JSON

Pass `--summary-json PATH` to write the same summary as a JSON report for
release automation. A relative path resolves against the workspace root, like
every other path `lading` accepts, and the `LADING_SUMMARY_JSON` environment
variable supplies the default:

<!-- tested-example: users-guide-example-38 -->

```bash
lading publish --summary-json target/publish-summary.json
```

If Cargo uploads a crate and the subsequent archive comparison fails, the
report keeps that crate's `published` outcome and marks the run `failed`. The
archive diagnostics identify the mismatch. The registry already holds the
uploaded version, so releasing corrected bytes requires a new version.

When used with `--expect-digests`, the report masks known credential values in
dynamic text fields. Field names, outcome labels, and counts keep their usual
format.

The report contains `schema_version`, `mode` (`live` or `dry-run`), `status`
(`succeeded` or `failed`), `plan_available`, `error` (a string or `null`), and
`crates`, with one entry per planned crate:

```json
{
  "crate": "alpha",
  "version": "0.1.0",
  "outcome": "dry_run_ok",
  "registry": null,
  "package": "succeeded",
  "publish": "succeeded",
  "detail": null
}
```

It also carries `totals` per outcome and separate `skipped_manifest` and
`skipped_configuration` lists, each entry naming a crate and version. When the
failure happens before planning, `plan_available` is `false`, `crates` is
empty, and `error` names the failure. A report write that fails is logged as a
warning and does not change the publish result.

At the end of the run, `lading publish` prints a summary of the publish plan it
computed, listing the crates to publish and any crates skipped because they are
marked `publish = false`, excluded via `publish.exclude`, or named in
`publish.exclude` but absent from the workspace:

<!-- tested-example: users-guide-example-23 -->

```plaintext
Publish plan for <workspace>
Strip patch strategy: all
Crates to publish (2):
- alpha @ 0.1.0
- beta @ 0.1.0
Skipped (publish = false):
- gamma
Skipped via publish.exclude:
- delta
Configured exclusions not found in workspace:
- missing
```

When no crates are publishable, the summary reports `Crates to publish: none`
instead of a list:

<!-- tested-example: users-guide-example-24 -->

```plaintext
Publish plan for <workspace>
Strip patch strategy: per-crate
Crates to publish: none
```

`bump` adopts the workspace `README.md` for any member crate that sets
`readme.workspace = true`. The adopted README is written into the crate
directory and relative Markdown links are rewritten so they still resolve from
that directory. `publish` then stages the already-prepared workspace into a
temporary directory before packaging.

Subprocess output is decoded as UTF-8 and captured in full. Lading first
mirrors each chunk through the configured text stream; if that stream rejects
Unicode, the exact UTF-8 bytes are written through its binary buffer when one
is available. For a text-only narrow stream, mirroring is disabled for that
stream while capture continues.

#### The README crates.io renders

Inheriting the README is not enough to publish the adopted copy.
`cargo publish` sends crates.io the README text in the publish request, and
reads it from the path the local manifest names. For `readme.workspace = true`
that is the workspace `README.md`, with its links unrewritten, even though the
crate archive holds the adopted copy.

So, in the staged copy only, `lading publish` rewrites
`readme.workspace = true` (or `readme = { workspace = true }`) to
`readme = "README.md"` for every publishable crate that inherits it. The
working tree keeps the inherited key, so `lading bump` can still refresh the
copy. Crates that name their own README are left alone.

Staging fails before anything is packaged if an inheriting crate has no
`README.md` in its directory. Run `lading bump`, commit the adopted copy, and
check that `publish.stage_exclude` does not omit it.

Two consequences follow from the staged manifest differing from the checkout:

- The packaged `Cargo.toml.orig`, and therefore the archive's SHA-256, differs
  from that of a plain `cargo package` run in the checkout. Record
  [expected digests](#recording-the-expected-digests) with
  `lading publish --record-digests`, which builds from the same staged copy.
- When `publish.stage_exclude` keeps `.git` in the copy, Cargo would refuse the
  rewrite as an uncommitted change, so Lading passes `--allow-dirty` to
  `cargo package` and `cargo publish`. Cargo then marks the archive's
  `.cargo_vcs_info.json` as dirty. `--forbid-dirty` still checks the source
  checkout before staging.

#### Verifying release provenance before a live publish

`lading publish --live` uploads crates that cannot be amended afterwards, so
the commit it publishes should be identifiable publicly. The optional
release-provenance check proves that before any pre-flight work runs:

- the workspace root `Cargo.toml` declares a semantic version;
- the tag rendered from `publish.provenance.tag_pattern` exists locally and
  points at `HEAD`;
- the same tag exists on the configured remote and names the same commit;
- `HEAD` still names that commit after the pre-flight has run.

The check also compares every publishable crate's version with the release
version, but only as advice: a mismatch is a warning, not a refusal.

Enable the check for one run with `--require-tag`:

<!-- tested-example: users-guide-provenance-flag -->

```bash
lading publish --live --require-tag
```

or for every run by setting `require_tag = true` in `[publish.provenance]`.
`--no-require-tag` disables a configured check for one invocation. No
environment variable backs the flag.

The check is live-only. A dry run publishes nothing, so an enabled check is
reported as not run at `INFO` and records no metric. It runs independently of
`--skip-preflight`, because skipping the compilation-heavy pre-flight must not
disable a publication-correctness guard.

A live publish refuses to continue, before the pre-flight, when:

- the root manifest declares no semantic version;
- the rendered tag name is not a valid Git tag;
- the tag does not exist locally, does not resolve to a commit, or does not
  point at `HEAD`;
- the tag is absent from the remote, or names a different commit there.

Each refusal names the tag, the commit when one was resolved, and the remote:

<!-- tested-example: users-guide-provenance-failure -->

```plaintext
Release provenance check failed: the release tag 'v0.10.0' points at <tag
commit>, but HEAD is <head commit>. Check out the tagged commit, or move the
tag to the commit being published.
```

A successful check states what it verified at `INFO`:

<!-- tested-example: users-guide-provenance-success -->

```plaintext
INFO: Release provenance: release tag 'v0.10.0' points at HEAD (<commit>) in <workspace>
INFO: Release provenance: remote 'origin' has release tag 'v0.10.0' at <commit>
INFO: Release provenance: all 3 publishable crate(s) carry version 0.10.0
INFO: Release provenance verified: version 0.10.0, tag 'v0.10.0' at <commit>, remote 'origin'
```

`publish.exclude` and `publish = false` remove crates from the version
comparison. A publishable crate whose version differs from the release version
is reported as a `WARNING` naming the crate and its version; the publish
continues, because a workspace may version crates independently.

The tag checks run before the pre-flight, and a pre-flight auxiliary build
command could check out a different commit. `lading` therefore resolves `HEAD`
again after the pre-flight and planning, immediately before it stages the
workspace, and refuses the publish if it moved. This is a precondition check on
`HEAD` at that moment: it proves which commit is checked out when staging
begins, not which tree is copied. The workspace graph is discovered only after
the pre-flight, because a `cargo metadata` call before it could rewrite a stale
`Cargo.lock` before its freshness was checked; the advisory crate-version
comparison uses that graph.

What the check proves is narrow: the tag names the commit at `HEAD`, and the
remote carries that tag. It cannot prove that the tree being packaged equals
the tagged tree, because packaging copies the working tree. Combine it with
`--forbid-dirty` when the publication must correspond to the tagged tree;
`--forbid-dirty` inspects the working tree before the pre-flight and again
immediately before staging, so a change an auxiliary build makes is caught by
the second inspection.

The remote is only addressed by name. `publish.provenance.remote` is validated
as a Git remote name, so a URL or a filesystem path cannot be configured, and
the name must match a remote configured in the repository: `git ls-remote`
would otherwise accept a path that happens to carry the tag. The probe never
sets `GIT_SSH_COMMAND`, so an operator's `core.sshCommand` or `GIT_SSH` still
selects the identity a private remote needs. It disables credential prompting
with `GIT_TERMINAL_PROMPT=0`, bounds a stalled HTTP transfer through
`http.lowSpeedLimit` and `http.lowSpeedTime`, and has a whole-invocation
deadline that terminates and reaps the child, so a stalled or prompting
transport cannot hold the release open. The probe's stderr is captured rather
than echoed, because it could carry credentials that are sanitized only before
the error message is built.

#### Measuring compiler-cache use during the packaged builds

`cargo package --verify` and `cargo publish --dry-run` compile each crate from
a packaged copy under `target/package/`, whose paths and manifest differ from
the workspace build, so whether those builds hit an
[sccache](https://github.com/mozilla/sccache) store is a separate question from
whether the workspace build did. Pass `--sccache-stats` to have
`lading publish` query the sccache binary named by `RUSTC_WRAPPER` for a
baseline before the first cargo build and again after every `cargo package` and
`cargo publish` invocation, and log one line per invocation with the counters
attributable to it:

<!-- tested-example: users-guide-example-25 -->

```bash
RUSTC_WRAPPER=/path/to/sccache lading publish --sccache-stats
```

<!-- tested-example: users-guide-example-26 -->

```plaintext
INFO: Compiler cache statistics enabled via /path/to/sccache
INFO: Compiler cache for cargo package alpha: 84.2s, requests=412 hits=398 misses=14 errors=0
INFO: Compiler cache for cargo publish alpha: 61.9s, requests=40 hits=40 misses=0 errors=0
INFO: Compiler cache over the publish pipeline: requests=452 hits=438 misses=14 errors=0
INFO: sccache statistics (cumulative for the server's lifetime):
Compile requests   11128
...
```

`requests` is sccache's `compile_requests`, `hits` and `misses` sum its
per-language cache counts, and `errors` sums its cache error, read error, write
error, and timeout counters. The per-crate and pipeline lines are differences
between snapshots, so the counters sccache itself reports are never reset: a
job-wide `sccache --show-stats` after the run still means what it did before.
The final block mirrors that cumulative report so the `Cache location` line is
on record.

Add `--sccache-stats-json PATH` (which implies `--sccache-stats`) to write a
JSON report alongside, for an artefact upload or a later comparison. A relative
`PATH` is resolved against the workspace root, like every other path `lading`
accepts:

<!-- tested-example: users-guide-example-27 -->

```bash
lading publish --sccache-stats-json target/sccache-publish.json
```

The report holds `wrapper`, the raw `baseline` and `final` payloads from
`sccache --show-stats --stats-format=json`, a `crates` list with one record per
cargo invocation (`crate`, `subcommand`, `seconds`, and the four counters), and
the pipeline `delta`.

Both flags default off and can be set from the environment as
`LADING_SCCACHE_STATS=1` and `LADING_SCCACHE_STATS_JSON=PATH`, which lets a CI
workflow turn the measurement on without editing a Makefile that hard-codes the
`lading publish` invocation. The pre-flight `cargo check` and `cargo test`
builds run before the baseline snapshot and are not counted.

The instrumentation never fails a run. When `RUSTC_WRAPPER` is unset or does
not name an `sccache` binary, or an sccache query fails part-way through,
`lading publish` logs a WARNING, stops querying, and carries on.

#### Checking archives against recorded digests

`cargo publish` packages a crate again and uploads the result, so nothing ties
the uploaded bytes to archives checked earlier. A release workflow that
packages in a job with no registry credential, records each archive's SHA-256,
and publishes from a second job that holds one can narrow that gap with
`--expect-digests`, which checks the packaged archive before publication and
detects a difference in the archive `cargo publish` uploads only after the
upload, when it cannot be undone:

```bash
lading publish --live --expect-digests digests.txt
```

Write `digests.txt` with
[`lading publish --record-digests`](#recording-the-expected-digests).
`digests.txt` is in `sha256sum` format: one
`<64 hex digits>  <name>-<version>.crate` entry per line, with two spaces
between the digest and the name. Blank lines are ignored; hex digits may be
either case.

```plaintext
3f4a0c9e5b7d1a2866c1e0b9d5a47f3c2e8b6a1d09f7c4e2b5a3d8c1f6e0a9b4  wireframe-0.4.0.crate
a1b2c3d4e5f60718293a4b5c6d7e8f9001122334455667788990aabbccddeeff  wireframe_testing-0.4.0.crate
```

A relative path resolves against the workspace root. Lading reads and validates
the file before it runs the pre-flight, stages the workspace, packages, or
uploads anything, and refuses to continue when:

- the file cannot be read, or a line is malformed, or a name appears twice;
- a publishable crate in the plan has no entry for its
  `<name>-<version>.crate`;
- an entry names an archive that is not one of the plan's, including a crate
  excluded by `publish.exclude`, or another version of a planned crate.

With the option set, lading then checks each crate's archive at four points and
records an outcome for it:

1. **Before packaging, when the version is already on crates.io.** Lading
   downloads the published archive from `static.crates.io` and compares it. An
   identical archive means a previous run of the same release got this far, so
   lading logs that the identical archive is already published and skips the
   crate. A different archive fails the run as a conflict, naming both digests;
   a published version cannot be replaced, so the remedy is a new version.
   Either way neither `cargo package` nor `cargo publish` runs for that crate,
   so the published bytes decide whatever a local build would produce, and a
   rerun of an interrupted release resumes safely. A dry run looks the version
   up once, before packaging, and skips both of that crate's dry-run steps.
2. **After `cargo package`.** The archive Cargo wrote in the staged workspace is
   hashed and compared. A difference stops the run before `cargo publish` runs
   for that crate or any crate after it, and the error names the crate, the
   expected digest, and the actual digest. In a dry run the same check applies
   to every archive that is packaged.
3. **After a successful `cargo publish`.** Cargo packages the crate again and
   lading compares the archive from Cargo's build directory. After a live
   publish the upload cannot be undone, so a difference is reported as an error
   saying the uploaded bytes differ from the expectation, which makes the run
   fail loudly. After `cargo publish --dry-run` a difference is a mismatch,
   reported before any live upload is attempted.
4. **Dry runs that cannot package.** When `--allow-unpublished-workspace-deps`
   downgrades a failed `cargo package` to a warning because a sibling version
   is not yet published, there is no archive to compare. That crate is reported
   as unverified, never as verified.
5. **Archives that cannot be reached.** When the archive Cargo wrote cannot be
   located or read, when the crates.io lookup gives up after its retries, or
   when Cargo reports a version as published that crates.io does not serve, the
   crate is recorded as unavailable and the run stops. Lading cannot tell
   whether that crate is safe, so it never guesses.

Each crate's outcome (`verified`, `already published and identical`, `conflict`,
`mismatch`, `unverified`, or `unavailable`) is logged as it is decided,
counted under [`publish.archive_check`](#publisharchive_check), and listed in
the publish summary:

```plaintext
Archive checks against /work/digests.txt:
- wireframe 0.4.0: already published and identical (skipping cargo publish)
- wireframe_testing 0.4.0: verified (uploaded archive matches)
```

Lading uses a private directory alongside the staged workspace for Cargo's
target and build output. Both commands use it even if Cargo is configured to
write to a shared output directory. Each check requires fresh output from its
Cargo command. Ordinary publication continues to use the configured Cargo
directories.

Both `cargo package` and `cargo publish` receive `--locked`. A lockfile that no
longer matches the manifests stops the run before Cargo can update it.

Use the same staging configuration when producing and checking the recorded
digests. If the reference archive came from a Git checkout and depends on
Cargo's Git-aware file selection, set `publish.stage_exclude = []` in the
release configuration and stage from a workspace root with a `.git` directory.
See [Staging exclusions](#staging-exclusions).

Only crates.io is supported, because the comparison in step 1 downloads from
it. Lading refuses `--expect-digests` early, with a clear error and before it
stages anything, when the effective default registry is not `crates-io`. It
follows Cargo's own order to find it: `CARGO_REGISTRY_DEFAULT`, then
`[registry] default` in `.cargo/config.toml` (or the legacy `.cargo/config`) in
the directory Cargo runs in and each ancestor, nearest first, then
`config.toml` in `$CARGO_HOME` (default `~/.cargo`). Publication runs from each
crate's own directory, so the search starts from the workspace root and from
every publishable crate's root, and a member's own `.cargo/config.toml` counts.
The same check runs again from the staged workspace and each staged crate root
after staging and before anything is packaged, because their parent directories
differ from the checkout's. Where a directory holds both `.cargo/config` and
`.cargo/config.toml`, Cargo reads only the extensionless `config`, and so does
lading. It also refuses when a publishable crate's `publish` key lists
registries without `crates-io`. A configuration file that exists but cannot be
read is an error, not a guess. As defence in depth, lading also passes
`--registry crates-io` to both `cargo package` and `cargo publish`, so nothing
it failed to see can send the upload elsewhere. Checked publishing requires
Cargo 1.90 or later for `cargo package --registry`.

Workspace discovery runs `cargo metadata --locked` for the same reason as the
`--locked` flags above. After pre-flight, Lading discovers the workspace again
and checks the new plan against the recorded digests. An auxiliary build that
changes a crate name or version stops the run before staging.

The digests describe archives built from one commit. A plain `cargo package` in
the checkout does not always build the bytes lading uploads, because lading
packages a staged copy and rewrites some of its manifests (patch stripping, and
[the adopted README](#the-readme-cratesio-renders)).
Record them with lading, as below. A difference stops the run at the first
crate with the mismatch error rather than uploading it.

##### Recording the expected digests

```bash
lading publish --record-digests digests.txt
```

The run goes through the same pre-flight, staging and manifest rewrites as any
publish. It then packages every publishable crate in one `cargo package` run,
with `--locked --registry crates-io`, and writes the file that
`--expect-digests` reads. It never runs `cargo publish` and needs no registry
credential. One run for all the crates means a crate can depend on a sibling
version that is not on crates.io yet. The summary lists what was written:

```plaintext
Archive digests recorded to /work/digests.txt:
- wireframe-0.4.0.crate 3f4a0c9e5b7d1a28...
```

A relative path resolves against the workspace root. Lading writes the file
only after every archive has been packaged and hashed; a failed run leaves no
new file. It refuses `--record-digests` together with `--live` or
`--expect-digests`, and under the same registry conditions as
`--expect-digests`.

Record and check under the same conditions, or the digests will differ:

- the same commit, with no uncommitted changes (a dry run allows them; pass
  `--forbid-dirty` to refuse);
- the same `publish` configuration, including `stage_exclude`, `strip_patches`
  and `exclude`;
- the same Cargo version, which decides how an archive is laid out.

Keep the file outside the checkout in the publishing job. A live publish
refuses a dirty working tree, and an untracked digest file counts.

Recording packages every crate in one run from the workspace root, so Cargo
does not read a `.cargo/config.toml` that sits in a crate's directory or in one
between it and the root, although publishing that crate does. Lading refuses to
record when a publishable crate has such a file; move the settings to the
workspace root.

If a release stops part way, publish again with the file already recorded
rather than recording a new one. `--keep-staging` retains lading's staged
workspace to investigate a mismatch. During a checked run the private
`.lading-cargo-*` directory contains the package archive under `package` and
the publish archive under `package/tmp-crate` on current Cargo.

With `--expect-digests` or `--record-digests`, lading always hides the exact
values of `CARGO_REGISTRY_TOKEN` and `CARGO_REGISTRIES_<NAME>_TOKEN` from
everything it relays from a subprocess to the console, every log record and
error lading prints (a filter on the log handlers and the error printer catch
what a specific formatter missed), the command line and the debug environment
log it writes, the spawn errors it raises, the failure messages it builds from
captured output, the arguments quoted in a failed auxiliary pre-flight
command's error, and the output of the workspace discovery a programmatic
caller triggers. What lading parses, such as `cargo metadata` JSON, is captured
exactly as written and never altered. Without `--expect-digests` none of this
applies and lading behaves as before, even with a token in its environment. The
values come from lading's environment, from the same variables in a pre-flight
`env_overrides` entry, and from the `registry.token` and
`registries.<name>.token` keys of `$CARGO_HOME/credentials.toml` (or the legacy
`credentials`). A relative `CARGO_HOME` is resolved as Cargo resolves it, from
each command's own working directory, so lading reads the credentials file each
command will use just before running it. With no non-empty `CARGO_HOME`, Unix
`HOME` selects `$HOME/.cargo` and a non-empty Windows `USERPROFILE` selects
`%USERPROFILE%/.cargo`. For an empty Unix `HOME`, lading checks both the
account's `.cargo` and the command-relative `.cargo`, which older Cargo
versions used. If the pre-flight builds, a build script, or Cargo print one, it
appears as `<redacted>` on the console, in the logs, and in error messages. If
a value could be confused with that placeholder, such as a named-registry token
that is just `redacted`, lading uses a placeholder built from a character no
value contains, such as `<********>`, instead. An unreadable credentials file
adds no values and logs a warning that does not quote it.

The limits are plain. Only those exact values are replaced, not patterns, so a
credential that reaches the output in a changed form, such as encoded, is not
caught. Credentials that an external Cargo credential provider supplies never
pass through lading, so lading cannot know them and cannot redact them. A
programmatic caller of `publish.run` must pass
`PublishOptions.cargo_environment` (lading refuses to run with digests without
it), and its default runner then hides the same values.

A workflow that records digests in one job and publishes in another:

```yaml
jobs:
  package:
    runs-on: ubuntu-latest   # no registry credential
    steps:
      - uses: actions/checkout@v4
      - uses: dtolnay/rust-toolchain@stable
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7
        with:
          python-version: '3.14'
      - run: python -m pip install 'lading>=0.4.0b2,<0.5'
      - run: lading publish --forbid-dirty --record-digests digests.txt
      - uses: actions/upload-artifact@v4
        with:
          name: digests
          path: digests.txt

  publish:
    needs: package
    runs-on: ubuntu-latest
    permissions:
      contents: read
      id-token: write         # lets the job request an OIDC token
    steps:
      - uses: actions/checkout@v4
      - uses: dtolnay/rust-toolchain@stable
      - uses: actions/download-artifact@v4
        with:
          name: digests
          path: ${{ runner.temp }}
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7
        with:
          python-version: '3.14'
      # Installed before the token exists, so nothing it installs sees it.
      - run: python -m pip install 'lading>=0.4.0b2,<0.5'
      # Exchanges the OIDC token for a short-lived crates.io token. The crate
      # must have a Trusted Publishing configuration for this workflow.
      - uses: rust-lang/crates-io-auth-action@v1
        id: auth
      # The token reaches this step, and only this step.
      - run: lading publish --live --expect-digests "$RUNNER_TEMP/digests.txt"
        env:
          CARGO_REGISTRY_TOKEN: ${{ steps.auth.outputs.token }}
```

Run the example once a Lading 0.4 release that provides `--record-digests` is
available on PyPI. The install range starts at 0.4.0b2 to exclude the earlier
beta. Only the `publish` job holds a credential. Lading checks the
`cargo package` archive against what the `package` job recorded before
publishing it (in a dry run, the archive `cargo publish --dry-run` packages as
well), and skips a version whose identical archive is already on crates.io. It
cannot check the archive `cargo publish` packages again for the real upload
until that upload has happened: a difference introduced then is detected only
after the upload, when it cannot be undone. The token is exchanged after lading
is installed and is exposed to the `lading publish` step alone, but that step
still runs the pre-flight builds and Cargo's verification build with the token
in their environment; `--skip-preflight` removes the first of these. The action
tags should be pinned to commit hashes in a real workflow. Both jobs must use
the same Rust toolchain.

#### Dry-run limitations with unpublished workspace dependencies

`cargo package` validates dependency versions against the live crates.io index,
even in dry-run mode. When two or more workspace crates are released together
for the first time and one depends on another at a version that is not yet on
crates.io, `cargo package` will fail. Cargo reports two variants of this
failure. When the dependency exists on the index but not at the required
version, the diagnostic names the requirement:

<!-- tested-example: users-guide-example-28 -->

```plaintext
error: failed to prepare local package for uploading

Caused by:
  failed to select a version for the requirement `inner_crate = "^0.8.0"`
  candidate versions found which didn't match: 0.7.0, 0.6.0, ...
  location searched: crates.io index
  required by package `outer_crate v0.8.0`
```

When the dependency has never been published at all — the first-publication
case for a newly extracted crate — Cargo instead reports:

<!-- tested-example: users-guide-example-29 -->

```plaintext
error: failed to prepare local package for uploading

Caused by:
  no matching package named `inner_crate` found
  location searched: crates.io index
  required by package `outer_crate v0.8.0`
```

`lading` recognizes both variants and applies the same publish-order guard to
each.

##### Why a dry run fails where a live run succeeds

A dry run uploads nothing. When Cargo packages a never-published sibling, such
as `outer` depending on `inner`, it resolves `inner` from the crates.io index.
A version that exists only in the workspace is not found, so `cargo package`
reports one of the two diagnostics above. A live run of the same workspace uses
the interleaved live pipeline: it packages and publishes `inner` before it
packages `outer`, so `outer` resolves the version that the run has just
uploaded.

Live success has conditions. `inner` must appear before `outer` in the publish
plan, must not be excluded from it, and must be available from the registry when
`outer` is packaged; every other pre-flight check must also pass.
Dependency-derived order places a dependency before its dependants, but an
explicit `publish.order` is used verbatim, so put the foundational crate first
in `publish.order` or omit `publish.order` and rely on the dependency graph.
Lading adds no separate registry wait; any waiting for the uploaded crate to
become available is Cargo's own behaviour.

This affects dry-run release trains that introduce a new shared version across
multiple workspace crates. Plain dry-runs still use Cargo's live index. By
default, `lading` downgrades these index-lookup failures to warnings when the
missing dependency is also in the publish plan and appears earlier in publish
order.

##### Manual staged publishing

`lading publish --live` has no per-crate selector: without exclusions, one live
invocation publishes the whole plan in its plan order. A dependency-derived
plan, or an explicit `publish.order` that puts the foundational crate first,
therefore uploads it before any dependant and needs no split. Split a release
manually only when you deliberately want the foundational crate uploaded in an
earlier live run, for example by temporarily adding the dependants to
`publish.exclude`. An explicit `publish.order` must then name only the crates
that remain publishable, because the planner rejects an order that references
an excluded crate or omits a publishable one. Restore both settings for the
second run, then run `lading publish` (dry-run) or `lading publish --live` for
the remaining workspace once the new version is indexed:

<!-- tested-example: users-guide-example-30 -->

```bash

# 1. With the dependants temporarily excluded, and publish.order naming only
#    the crates that remain publishable, publish the foundational crate live.
#    Without the exclusions this invocation publishes the whole plan in order.
lading publish --live --workspace-root path/to/workspace

# 2. Restore publish.exclude and publish.order. Once the new version is
#    indexed, publish (or dry-run) the remaining crates.
lading publish --workspace-root path/to/workspace
```

An ordinary live run executes `cargo package` for every planned crate. When
`cargo publish` reports an existing version, lading logs a warning and
continues. With `--expect-digests`, lading checks the registry archive first
and skips both Cargo steps if it matches. In either mode, the second invocation
uploads only the versions still missing.

##### `--allow-unpublished-workspace-deps` (dry-run only)

For CI gating where a real publish is not desirable, dry-run mode defaults to
the same behaviour as passing `--allow-unpublished-workspace-deps`: it
downgrades the index-lookup failure to a warning when the missing dependency is
itself part of the planned publish set and appears earlier in publish order:

<!-- tested-example: users-guide-example-31 -->

```bash
lading publish --allow-unpublished-workspace-deps
```

The override applies to both the `cargo package` step and the subsequent
`cargo publish --dry-run` step (which packages internally and hits the same
crates.io index lookup). A downgraded failure is still a failure: Cargo did not
successfully package or verify that crate, and the dry run continues without
validating it. The warning names the crate and the unindexed dependency, so the
gap stays visible in the run's output.

Use `--no-allow-unpublished-workspace-deps` to opt out during dry-runs and keep
Cargo's index lookup strict:

<!-- tested-example: users-guide-example-32 -->

```bash
lading publish --no-allow-unpublished-workspace-deps
```

`--allow-unpublished-workspace-deps` is rejected when combined with `--live`
because the failure cannot be bypassed during a real publish.
`--no-allow-unpublished-workspace-deps` remains valid with `--live`; it
preserves the strict behaviour that live publishes already use.

The failure stays fatal with `--no-allow-unpublished-workspace-deps`, and for
programmatic callers with a default `PublishOptions()`, whose
`allow_unpublished_workspace_deps` field defaults to `False`. It also stays
fatal when the missing dependency is **not** in the publish plan, when it
appears **after** the current crate in `publish.order`, or when Cargo's failure
is not a recognized index-miss diagnostic naming that dependency. Fix the
explicit `publish.order` so foundational crates come before dependants, or
remove `publish.order` and rely on dependency-derived topological sorting. Each
such downgrade is counted and surfaced in the metrics summary emitted at exit;
see [Observability](#observability).

## Configuration reference (`lading.toml`)

`lading` looks for `lading.toml` in the workspace root. The file must be a TOML
table at the top level. Unknown keys are rejected with a configuration error.

All paths and globs are interpreted relative to the workspace root.

### Complete example

<!-- tested-example: users-guide-complete-config -->

```toml
[bump]
exclude = ["some-private-crate"]
lockfile_manifests = ["crates/nested/Cargo.toml"]
rebuild_lockfiles = true

[[bump.manifest_rewrites]]
paths = ["tests/fixtures/published-gpui-e2e/Cargo.toml"]
dependencies = true
string_values = [
  { table = ["patch", "crates-io"], field = "path" },
]

[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
command_languages = ["console", "sh", "bash", "shell"]

[bump.readme]
format_command = ["mdtablefix", "--in-place", "--wrap"]

[publish]
exclude = ["some-internal-tooling-crate"]
order = ["core", "utils", "app"]
stage_exclude = [".git", "target", "venv"]
strip_patches = "per-crate" # "all" | "per-crate" | false

[publish.provenance]
require_tag = false
tag_pattern = "v{version}"
remote = "origin"

[preflight]
skip = false
test_exclude = ["slow-integration-suite"]
unit_tests_only = false
aux_build = [["cargo", "+nightly", "test", "-p", "lint", "--no-run"]]
compiletest_extern = { ui_test_helpers = "target/debug/deps/libui_test_helpers.so" }
env = { DYLINT_LOCALE = "en_GB" }
stderr_tail_lines = 40
```

### `[bump]`

- `exclude`: array of strings, default `[]`. Crate names to exclude from
  manifest updates.
- `lockfile_manifests`: array of strings, default `[]`. Additional
  `Cargo.toml` manifests whose effective workspace `Cargo.lock` files should be
  regenerated after `lading bump`. Git-tracked lockfiles are discovered and
  regenerated automatically. Configured manifests are needed for lockfiles that
  git does not track (for example, generated fixtures listed in `.gitignore`),
  and for all nested lockfiles when the workspace is outside a Git repository,
  where tracked-lockfile discovery cannot run at all. Each manifest is
  validated as a confined regular file and resolved through Cargo to the
  workspace root that owns it; a member manifest reports the outer lockfile,
  while a standalone nested workspace reports its own. A manifest listed here
  is an explicit request and is never reported as not-regenerated, even when it
  is a member; only a git-discovered member lockfile is. Staging copies such
  fixtures into the staged workspace regardless of `.gitignore`, because it
  filters only by `publish.stage_exclude`; see
  [staging exclusions](#staging-exclusions). The workspace root `Cargo.toml` is
  always included and should not be listed.
- `rebuild_lockfiles`: boolean, default `true`. Controls whether `lading bump`
  regenerates the workspace lockfile, discovered tracked lockfiles, and
  configured nested lockfiles after manifest updates. Pass
  `--no-rebuild-lockfiles` to skip regeneration for a single run, or
  `--rebuild-lockfiles` to force regeneration when `rebuild_lockfiles` is
  configured as `false`.
- `readme`: table, described under [`[bump.readme]`](#bumpreadme).
- `manifest_rewrites`: array of `[[bump.manifest_rewrites]]` tables, default
  `[]`. Each table opts selected non-member manifests into dependency and
  string-value rewrites. Configure relative `paths` or globs and, when needed,
  `string_values` selectors. The rewrite stage does not add lockfile targets;
  use `lockfile_manifests` for an untracked fixture lockfile.

For workspace and member manifests, a bump applies the target version with the
requirement's operator prefix and replaces the complete requirement. Configured
non-member rewrites instead replace the first comparator and keep later
comma-separated comparators verbatim, so `>=0.6.0-beta4, <0.7` becomes
`>=0.6.0, <0.7` in a selected fixture. If the rewritten first comparator or a
retained later comparator excludes the target, `lading bump` logs a warning
naming the bound, even when the requirement text does not change; a strict
first operator (`<` or `>`) therefore warns after rewriting. Cargo lockfile
regeneration remains the final check when enabled.

Lockfile regeneration runs
`cargo update --workspace --manifest-path <manifest>` for the workspace root,
each configured nested manifest, and each manifest adjacent to a discovered
git-tracked lockfile. This updates workspace package entries while avoiding a
full transitive dependency refresh.

Regeneration is not atomic, and `lading bump` attempts every manifest rather
than stopping at the first Cargo failure. Manifest versions are written before
any lockfile is refreshed, so a failure leaves the workspace inconsistent: the
manifests carry the new version but the affected lockfiles do not. When several
lockfiles are regenerated, `lading` raises one aggregated error that lists
every failed manifest with the exact repair command to run:

<!-- tested-example: users-guide-example-33 -->

```plaintext
Cargo lockfile regeneration failed for 2 manifest(s). Manifests already carry
the new version, so the workspace is inconsistent until each lockfile below is
repaired:
- Cargo lockfile regeneration failed for crates/a/Cargo.toml with exit code 101: <cargo error>
  cargo update --workspace --manifest-path crates/a/Cargo.toml
- Cargo lockfile regeneration failed for crates/b/Cargo.toml with exit code 101: <cargo error>
  cargo update --workspace --manifest-path crates/b/Cargo.toml
```

When one manifest was attempted, its lone failure surfaces the plain Cargo
error instead, naming the manifest and exit code without a repair command. To
recover, fix the underlying Cargo error and run
`cargo update --workspace --manifest-path <manifest>` for that manifest, or use
`--no-rebuild-lockfiles` and regenerate the lockfiles manually before
committing the bump. A same-version rerun is not a repair: it finds no manifest
changes and therefore skips lockfile regeneration, even when an earlier
regeneration failed after the manifests were already written. Run the repair
command from the workspace root, or pass an absolute manifest path, because a
relative path resolves against the shell's current directory.

#### Rewriting configured non-member manifests

`manifest_rewrites` is an explicit allowlist for standalone fixture manifests.
Each group accepts these fields:

- `paths`: non-empty array of workspace-relative manifest paths or globs.
  Absolute or drive/rooted paths, parent-directory segments, and leading or
  trailing whitespace are rejected. Globs must match at least one file. Every
  match must resolve inside the workspace, name a `Cargo.toml` file, and refer
  to a regular file. An existing path is treated literally even when its name
  contains glob metacharacters; otherwise, those characters expand as a glob.
- `dependencies`: boolean, default `true`. Matching Cargo dependency
  requirements are updated by package name. When a dependency table sets
  `package`, that value is authoritative; otherwise the dependency key supplies
  the package name. This supports renamed dependency keys whose `package` value
  names an updated workspace crate. The rewrite visits top-level,
  target-specific, and workspace dependency sections. Path-only entries and
  entries with `workspace = true` are left alone. Setting
  `dependencies = false` requires at least one `string_values` selector in the
  same group; otherwise configuration loading fails.
- `string_values`: array of selector tables, default `[]`. Each selector has a
  non-empty literal `table` path, an optional `field`, and an optional
  `template`. Table segments and fields cannot have leading or trailing
  whitespace. With `field` set, the selected field is visited in each inline or
  standard sub-table entry. Without it, direct string values in the selected
  table are visited. A missing table or field and a non-string value are no-ops.

The default template is `"{crate}-{version}"`. It may use only `{crate}` and
`{version}`, and must include exactly one `{version}` field. A repeated
`{version}` field is rejected because one occurrence can fall inside protected
SemVer text, and leaving that occurrence unchanged would otherwise suppress a
sibling rewrite. Format specifications, conversions, positional fields, and
unknown placeholders are configuration errors. Before rewriting, lading reads
pre-bump versions from the workspace graph discovered at command entry,
resolving `version.workspace = true` through `[workspace.package].version`. The
new version is the requested bump version. A template starting with `{crate}`
requires a crate-name boundary before the match; one starting with `{version}`
requires a boundary before the version that rejects letters, digits, and
periods while allowing plus signs and hyphens. A plus sign that starts SemVer
build metadata is not treated as a boundary, so versions anywhere in that
metadata remain unchanged, including `9.0.0+build-1.2.3`. A template ending with
`{crate}` requires a crate-name boundary after the match; one ending with
`{version}` requires a boundary after the match that rejects letters, digits,
periods, plus signs, and hyphens. An adjacent `.crate` extension or `-extra`
suffix therefore blocks the match. Versions nested in another SemVer
prerelease, such as `9.0.0-1.0.0` or `9.0.0-rc.alpha-1.0.0`, also remain
unchanged. These rules keep `rstest-bdd` from matching inside
`rstest-bdd-harness` and prevent `0.6.0-beta4` matching the prefix of
`0.6.0-beta40`. SemVer protection applies only when the complete configured
rendering consists of SemVer identifier characters; a slash in a staged path
keeps that rendering eligible for rewriting. If distinct crates render the same
old text but different target text, planning fails with the affected manifest
path instead of choosing one replacement. Version-only selectors leave selected
versions that do not match a workspace crate's pre-bump version unchanged,
since the selector cannot attribute those values to a crate. A version-only
selector also cannot identify which unmatched version belongs to an updated
crate. The same limit applies to crate-qualified templates. A value with that
crate name but an unmatched version may be an intentional historical reference.
Rewrites replace exact renderings made from the pre-bump workspace versions;
each selector reads values as they stood before the string rewrite pass, so
selectors do not cascade into text written by earlier selectors. Unmatched
selected text remains unchanged. If overlapping selectors produce different
replacements for the same value, planning fails with the manifest path.

The root manifest and all workspace-member manifests are skipped even when a
configured glob selects them. Repeated groups selecting the same non-member
manifest enable dependency rewrites if any group enables them and combine all
string selectors. Invalid selectors, groups with `dependencies = false` and no
`string_values`, empty globs, missing manifests, paths outside the workspace,
and malformed TOML stop the bump. Every selected target and its complete new
text are validated before any file is written. Configured rewrites commit with
the manifest writes, after member manifests and before documentation, README
transposition and lockfile regeneration. During a dry run, the result lists
each changed fixture manifest while its contents remain unchanged; configured
lockfile projection still runs without invoking Cargo.

Each write is atomic, but the commit is not. If a later write fails, earlier
writes remain in place and lockfile regeneration is skipped. Because every
target and every replacement is validated before the first write, `lading bump`
deliberately does not roll back a partially committed plan. A plain rerun is
not a repair: workspace and member manifests may already carry the target
version, so the rerun treats that version as its pre-bump source and can leave
remaining fixture strings unchanged. Inspect every planned destination that did
not receive its rewrite: the failed manifest named in the error, and any
manifest later in the plan that was never attempted. Complete all of those
edits, then regenerate the affected lockfiles with
`cargo update --workspace --manifest-path <manifest>`. Alternatively, restore
the run's committed manifest changes from version control before rerunning.

A live run holds a per-workspace advisory lock from planning through commit and
lockfile regeneration, so a second Lading bump for the same workspace fails
before changing a file instead of interleaving with the first. The lock lives
in a stable per-user state directory derived from the account's passwd entry,
independent of each process's `HOME` and `XDG_CACHE_HOME`. A POSIX host must
therefore provide a passwd entry and a writable home for the account that runs
`lading bump`; a container invoked with a numeric UID and no account entry must
add one, and an account whose home is read-only must provision the derived lock
directory as a private, account-owned directory.

The lock directory is
`<passwd home>/.local/state/lading/workspace-write-locks`. To provision it for
an account whose home is not otherwise writable:

```sh
home=$(getent passwd "$ACCOUNT" | cut -d: -f6)
install -d -m 0700 "$home/.local/state/lading/workspace-write-locks"
chown "$ACCOUNT" "$home/.local/state/lading/workspace-write-locks"
```

Every parent directory must be searchable by the account, and the lock
directory itself must be owned by it with mode `0700`. Lading fails closed with
the derived path in the message when it cannot create or validate that
directory. Editors and tools that ignore advisory locks can still race the run
after validation.

For example, the `rstest-bdd` published GPUI fixture can opt into rewriting its
dependency requirements and staged package patch paths:

<!-- tested-example: bump-manifest-rewrites-rstest-bdd -->

```toml
[[bump.manifest_rewrites]]
paths = ["tests/fixtures/published-gpui-e2e/Cargo.toml"]
dependencies = true
string_values = [
  { table = ["patch", "crates-io"], field = "path" },
]
```

Before `lading bump 0.6.0`, that fixture may refer to `0.6.0-beta4` in
dependency requirements and to `rstest-bdd-0.6.0-beta4` in staged package
paths. The bump changes those configured references to `0.6.0` and reports the
fixture manifest. Manifests beside Git-tracked `Cargo.lock` files are
discovered automatically. For a fixture whose lockfile is untracked or ignored,
also list its manifest in `bump.lockfile_manifests`, even when Git tracks that
manifest.

### `[bump.documentation]`

- `globs`: array of strings, default `[]`. Glob patterns for Markdown files
  whose TOML code fences should be updated. Every dependency table location a
  bump recognizes is rewritten, including `[workspace.*]` and
  `[target.<spec>.*]`; see the bump section above for the list and its limits.
- `command_languages`: array of strings, default `[]`. Fence languages whose
  Cargo install commands should also be rewritten. Entries must contain no
  whitespace or backtick; they are lower-cased and de-duplicated, and `toml` is
  rejected because TOML fences are always scanned. See
  [Cargo install command rewriting](#cargo-install-command-rewriting) for the
  recognized forms and their limits.
- `exclude`: array of strings, default `[]`. Glob patterns subtracted from the
  files selected by `globs`. Exclusions are expanded with the same confined,
  non-following policy as inclusions and applied after expansion. An unmatched
  pattern is a no-op, and a pattern that matches only a directory excludes
  nothing beneath it; use `docs/archive/**/*.md` to exclude a tree. An excluded
  file is not read or rewritten. A `<!-- lading: no-bump -->` comment before a
  TOML fence preserves that fence instead; see
  [Keep historical examples at their published versions](#keep-historical-examples-at-their-published-versions).
  This key was introduced in lading 0.5.0; earlier releases reject it as
  unknown.

### `[bump.readme]`

- `format_command`: array of strings, optional, absent by default. A program and
  its arguments, run on each README that `bump` adopts from the workspace,
  after link rewriting. The array must not be empty, and a single string is
  rejected. Without this key the rewritten text is used as it is.

The command follows these rules:

- It edits a file in place. Lading appends the path of a temporary file named
  `README.md`, outside the workspace, as the final argument, and reads that
  file back. Output written to standard output is not used.
- It runs without a shell, with the workspace root as its working directory. A
  formatter that looks for its configuration beside the file it formats will
  not find the workspace's configuration, so pass the configuration explicitly.
- It must exit with status zero within 60 seconds. Otherwise the bump stops with
  a `Preflight error:` diagnostic and no file is written.
- It also runs under `--dry-run`, so that the preview matches a live run. Only
  the temporary file is written.
- It is not applied when the root package adopts the README, because that file
  is the source itself.

`lading.toml` names this program, and `bump` would run it with the invoking
process's environment, so explicit command-line approval is required. Without
`--trust-readme-formatter`, a bump of a workspace that sets `format_command`,
dry runs included, stops before it changes anything and names the command it
would have run. Once the command has been reviewed, rerun with the flag:

```bash
lading bump 1.2.3 --trust-readme-formatter
```

### `[publish]`

- `exclude`: array of strings, default `[]`. Crate names to exclude from
  publication.
- `order`: array of strings, default `[]`. Explicit publish order; overrides
  dependency-derived ordering when present.
- `stage_exclude`: array of strings, default `[".git"]`. Paths omitted from the
  staged workspace copy, as glob patterns relative to the workspace root. A
  pattern without `/` matches a name at any depth; a pattern with `/` matches
  the whole workspace-relative path, and its `*` can span `/`. A leading `**/`
  makes the remainder match at any depth. A configured list replaces the
  default, and `[]` copies everything. Staging refuses a pattern that would
  remove a required manifest. See [staging exclusions](#staging-exclusions).
- `strip_patches`: one of `"all"`, `"per-crate"`, or `false`; default
  `"per-crate"`. Controls how `[patch.crates-io]` is edited in the staged
  workspace before packaging.
- `provenance`: table of release-provenance settings; see
  [`[publish.provenance]`](#publishprovenance).

### `[publish.provenance]`

These settings control the optional release-provenance check that a live
publish runs before its pre-flight. The check is live-only and disabled by
default.

- `require_tag`: boolean, default `false`. Require a live publish to prove its
  release provenance. `--require-tag` and `--no-require-tag` override the
  setting for one invocation.
- `tag_pattern`: string, default `"v{version}"`. Template for the release tag.
  It must contain exactly one `{version}` placeholder and no other braces, so
  `"release-{version}"` is valid and `"release"` or `"{version}-{arch}"` are
  rejected.
- `remote`: string, default `"origin"`. Name of the Git remote the release tag
  must exist on. It must be a remote name, not a URL or a path: the value may
  not be empty, start with `-`, or contain whitespace, `:`, or `..`.

### Observability

Subprocess relay decisions also produce an `INFO` log whose stable prefix is
`relay observability event:`. Each event has four bounded fields:

- `operation` is `relay_mirror` for decoded child-output mirroring.
- `stream` is `stdout` or `stderr` for the child pipe.
- `transition` is `text_to_binary` when mirroring switches to the parent
  stream's UTF-8 buffer, or `disable_mirroring` when mirroring stops.
- `error_category` is `unicode_encode` when the text stream rejects Unicode,
  or `broken_pipe` when the parent pipe closes.

Events contain no subprocess payload, decoded output or command arguments.
Lading continues capturing complete decoded output even when mirroring switches
to binary mode or is disabled for a text-only stream.

When `lading` runs, a structured JSON summary may appear in the log output at
`INFO` level just before the process exits. The flush is process-wide — any
command can emit it — and reports whichever metrics that run recorded. For
example, a `publish` run that downgraded an index-lookup failure emits:

<!-- tested-example: users-guide-example-34 -->

```plaintext
lading metrics summary: [{"metric": "publish.index_lookup_downgrade",
  "labels": {"missing_crate": "...", "subcommand": "..."}, "value": 1}]
```

Each entry records a counter name, the label values that identify it, and the
accumulated count for the current invocation. The summary line is omitted
entirely when no metrics were recorded (quiet runs stay quiet).

#### `bump.manifest_rewrite.run`

Counts planning and application outcomes for configured non-member manifest
rewrites. Labels are bounded to these values:

- `phase` — `planning` or `application`.
- `outcome` — `planned`, `applied`, `skipped`, or `failed`.
- `dry_run` — `true` or `false`.
- `error_category` — `none`, `planning`, or `write`.

#### `bump.manifest_rewrite.duration`

Planning failures record the planning duration. When the rewrite application
stage runs, one duration observation covers manifest resolution and planning
plus application, including application failures. It excludes workspace and
member manifest updates between those intervals. A workspace or member manifest
write failure between planning and application emits no duration. Labels are
`outcome`, `dry_run`, and `error_category`, with the values documented above.
Runs with no `bump.manifest_rewrites` configuration emit no rewrite metrics. A
failed rewrite write emits one `manifest_rewrite failed:` error event naming
the path and reporting completed and planned writes.

#### `publish.cargo.duration`

One duration observation per `cargo package` or `cargo publish` invocation in
the publish pipeline, recorded whether or not the invocation succeeded. Labels:

- `subcommand` — `package` or `publish`.
- `crate` — the crate the invocation ran for.

#### `publish.crate`

One increment per planned crate, recorded once when the run ends, including on
failure. Labels:

- `crate` — the crate name.
- `outcome` — `published`, `dry_run_ok`, `already_published`,
  `dry_run_downgraded`, `failed`, or `not_attempted`, with the meanings given in
  [the end-of-run outcome summary](#the-end-of-run-outcome-summary).

Crates skipped by `publish = false` or `publish.exclude` are not planned for
publication and have no series. A run that fails before planning records no
`publish.crate` series at all.

#### `publish.preflight`

Incremented once per `lading publish` run when the pre-flight resolves,
including when it fails. Labels:

- `mode` — `skipped` or `executed`.
- `source` — `configuration`, `command-line`, `environment`, or `in-process`;
  the input that decided `mode`. The last covers a caller that drives the
  command in process rather than through a parsed command line.

#### `publish.preflight.duration`

One duration observation per `lading publish` run, covering the whole
pre-flight, recorded whether or not it succeeded. Labels:

- `mode` — `skipped` or `executed`, which makes the saving from a skip
  directly comparable.
- `source` — the same values as `publish.preflight`, so a skip requested by
  the environment is distinguishable from one the configuration asked for.

#### `publish.provenance.check`

Incremented once per started release-provenance check on a live publish. A
disabled check, or one enabled for a dry run, records nothing. Labels:

- `check` — `release_version`, `local_tag`, `remote_tag`, `crate_versions`, or
  `head_stable`; the last is the post-pre-flight check that `HEAD` still names
  the verified commit.
- `outcome` — `passed`, `failed`, `warning`, or `error`. `failed` is a refused
  release; `warning` is a crate-version mismatch that did not stop the publish;
  `error` is an operational failure such as an unreachable remote.

#### `publish.sccache.query`

Incremented once per sccache statistics query while the instrumentation is on
(`--sccache-stats`, or a `--sccache-stats-json` path, which implies it). Labels:

- `outcome` — `success` or `failure`; a failure also disables further queries
  for the rest of the run.

#### `publish.index_lookup_downgrade`

Incremented on each downgrade event when a crates.io index-lookup failure for a
sibling workspace dependency is downgraded to a warning because
`allow_unpublished_workspace_deps` is enabled. Labels:

- `subcommand` — the Cargo subcommand that failed (`package` or `publish`).
- `missing_crate` — the name of the workspace dependency absent from the index.

#### `publish.archive_check`

Incremented once for each archive outcome decided under `--expect-digests`.
Labels:

- `outcome` — `verified`, `already_published`, `conflict`, `mismatch`,
  `unverified`, or `unavailable` (the archive could not be located, read, or
  fetched from crates.io). A crate that is packaged, found already published,
  and so skipped counts as `verified` and then `already_published`; a crate
  that is uploaded counts as `verified` at packaging and again after the upload.

#### `publish.archive_fetch`

Incremented once for each attempt to download a published archive from
crates.io under `--expect-digests`, so the sum over its labels is the number of
attempts. Labels:

- `result` — `succeeded` (the archive was downloaded and hashed),
  `not_published` (crates.io has no such version), `retried` (the attempt
  failed transiently and another follows), or `unavailable` (the final attempt
  failed and the lookup gave up). The counter never carries a URL, crate name,
  or error text.

A retry also logs a warning naming the attempt, the elapsed milliseconds, and
the milliseconds of the 180-second budget left. A lookup that gives up logs one
error line with the number of attempts, the elapsed milliseconds, and a failure
category (`http_status`, `timeout`, `network`, `incomplete_body`,
`budget_exhausted`, `oversized_response`, or `other`), and the crate's
[`publish.archive_check`](#publisharchive_check) outcome is `unavailable`.

#### `publish.credentials.check`

Incremented once per registry checked before a live publish's pre-flight, or
once with `outcome="not-applicable"` when the workspace has no publishable
crate. Dry runs record nothing. Labels are closed enumerations, so registry
names, paths, provider names, and token values never become labels:

- `outcome` — `found`, `missing`, `indeterminate`, `provider-deferred`, or
  `not-applicable`.
- `source` — `environment`, `credentials-file`, `configuration`, `provider`,
  or `none`. It names the source that supplied the token, or the source that
  made the result indeterminate.

### `[preflight]`

- `skip`: boolean, default `false`. Skip the pre-flight auxiliary builds,
  `cargo check`, and `cargo test` because the caller has already verified the
  workspace. The `Cargo.lock` freshness check always runs. The working-tree
  guard is a separate stage before the pre-flight and is not disabled by a
  skip; it follows the mode-dependent `--forbid-dirty` default described in
  [Skipping a pre-flight the caller has already run](#skipping-a-pre-flight-the-caller-has-already-run).
- `test_exclude`: array of strings, default `[]`. Crate names to exclude from
  `cargo test` by passing `--exclude`.
- `unit_tests_only`: boolean, default `false`. Append `--lib --bins` to the
  pre-flight `cargo test` invocation.
- `aux_build`: nested array of strings, default `[]`. Extra tokenized commands
  to run before cargo pre-flight checks.
- `compiletest_extern`: table of string keys and values, default `{}`. Extra
  `--extern` entries to append to `RUSTFLAGS` for compiletest-style suites.
- `env`: table of string keys and values, default `{}`. Environment overrides
  applied to git/cargo invocations run by `publish`.
- `stderr_tail_lines`: integer greater than or equal to zero, default `40`.
  Number of lines to tail from referenced `*.stderr` files when tests fail.

## Reference: CLI flags and environment variables

### `--workspace-root`

`--workspace-root` specifies the workspace root explicitly. The flag can appear
before or after the subcommand:

<!-- tested-example: users-guide-example-35 -->

```bash
lading --workspace-root /path/to/workspace bump 1.2.3
lading bump 1.2.3 --workspace-root /path/to/workspace
```

When present, the resolved path is also exported as `LADING_WORKSPACE_ROOT` for
the duration of the command.

### `--skip-preflight`

`lading publish --skip-preflight` suppresses the pre-flight auxiliary builds,
`cargo check`, and `cargo test`; `--no-skip-preflight` reinstates them when
`[preflight] skip` is set. The environment variable `LADING_SKIP_PREFLIGHT`
supplies the default for the flag, which lets a CI workflow skip the repeat
without editing the command line it invokes. See
[Skipping a pre-flight the caller has already run](#skipping-a-pre-flight-the-caller-has-already-run).

### `--expect-digests`

`lading publish --expect-digests PATH` checks each archive's SHA-256 against the
`sha256sum`-format file at `PATH`: a packaged archive that differs is refused
before publication, and a difference in the archive `cargo publish` uploads is
detected only after the upload. It passes `--locked` to `cargo package` and
`cargo publish`, compares an already-published version with the file instead of
silently skipping it, and supports crates.io only. A relative `PATH` resolves
against the workspace root. See
[Checking archives against recorded digests](#checking-archives-against-recorded-digests).

### `--require-tag`

`lading publish --live --require-tag` proves release provenance before the
pre-flight: the release tag must exist locally at `HEAD` and on the configured
remote at the same commit. `--no-require-tag` disables a check enabled by
`publish.provenance.require_tag`. A dry run ignores the check because it
publishes nothing. See
[Verifying release provenance before a live publish](#verifying-release-provenance-before-a-live-publish).

### `--sccache-stats` and `--sccache-stats-json`

`lading publish --sccache-stats` queries the sccache binary named by
`RUSTC_WRAPPER` around every cargo build and logs one compiler-cache summary
line per `cargo package` or `cargo publish` invocation (two per crate in a dry
run); `--sccache-stats-json PATH` also writes a JSON report and implies
`--sccache-stats`. The environment variables `LADING_SCCACHE_STATS` and
`LADING_SCCACHE_STATS_JSON` supply defaults for the two flags. See
[Measuring compiler-cache use during the packaged builds](#measuring-compiler-cache-use-during-the-packaged-builds).

### `LADING_LOG_LEVEL`

Set `LADING_LOG_LEVEL` to control verbosity (`DEBUG`, `INFO`, `WARNING`,
`ERROR`, `CRITICAL`). The default is `INFO`.

### Output streams and exit codes

`lading` writes command output and diagnostics to different streams, so a
pipeline can read stdout without filtering error text.

- **stdout** carries help, usage, and command summaries. A summary is printed
  once, as plain text: it is not wrapped to the terminal width and carries no
  colour codes, so a caller may parse it.
- **stderr** carries diagnostics, including unknown subcommands, invalid
  argument values, missing required options, configuration errors, and
  workspace errors.

The exit status is:

| Status | Meaning                                                         |
| ------ | --------------------------------------------------------------- |
| 0      | The command succeeded.                                          |
| 1      | A command failed, or an argument or configuration was rejected. |
| 2      | No subcommand was given; usage was printed to stdout.           |
| 130    | The run was cancelled with an interrupt.                        |

A command that fails always exits non-zero, whether it is run through the
installed `lading` script or through `python -m lading.cli`. The policy is
recorded in
[ADR-011](adrs/adr-0011-cyclopts-4-cli-result-and-diagnostic-boundary.md).
