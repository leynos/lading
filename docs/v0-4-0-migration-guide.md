# Migration guide: v0.3.1 to v0.4.0

Lading 0.4.0 raises the interpreter floor from CPython 3.13 to CPython 3.14. It
also makes the command-line boundary explicit: diagnostics that an earlier
dependency rendered on stdout are now written to stderr, and command summaries
are printed once, unwrapped and without colour. Existing flags and
`lading.toml` keys keep their meaning; the release adds the opt-in
`[[bump.manifest_rewrites]]` allowlist, `publish.stage_exclude`, the
`lading bump --diff` flag (which requires `--dry-run` and is described below),
and the opt-in publish `--expect-digests` flag. The release also adds Python
modules and per-crate publish outcome reporting. `publish.stage_exclude`
changes what a staged publish tree contains and therefore which files
`cargo package` may publish. On the published Python surface,
`staged_workspace` and `prepare_workspace` gain a keyword-only `stage_exclude`
parameter that defaults to `(".git",)`, so programmatic staging no longer copies
`.git` unless the caller passes `stage_exclude=()`. An environment already
running 3.14 that only reads successful output needs no action beyond the
version bump itself, unless a published crate relies on the old Git-aware file
selection; see [Publish staging exclusions](#publish-staging-exclusions). A
script that parses `lading publish` log lines should review
[Publish outcome reporting](#publish-outcome-reporting) for the new per-crate
text.

When 0.4.0 is released, its tagged build will also be published to PyPI as a
source distribution and pure-Python wheel. GitHub Releases will retain both
files for direct download. Use PyPI for a normal package installation; choose
the matching GitHub release to download an artefact directly. No project
configuration changes are needed to move an existing install to PyPI.

Subprocess output relays also emit additive, privacy-safe `INFO` decision
events with the prefix `relay observability event:`. They describe relay
fallback and disablement decisions without including child-process output. This
adds no configuration or invocation change; see
[Observability](users-guide.md#observability) for the event contract.

Lading 0.4.0 adds an optional `[[bump.manifest_rewrites]]` allowlist for
selected non-member Cargo manifests. When configured, `lading bump` updates
matching dependency requirements and version-bearing TOML strings before
lockfile regeneration. The setting is empty by default, and a configuration
that does not use it keeps its previous bump behaviour. Configuration errors
for these records are reported as `ConfigurationError` and remain importable
from `lading.config`; the records and validation helpers are also available
from the new `lading.config_manifest_rewrites` module. See
[Rewriting configured non-member manifests](users-guide.md#rewriting-configured-non-member-manifests).

The bump documentation pass is also narrower. It no longer inserts or rewrites
a package version in a TOML fence that does not name a bumped crate, so a guide
that mixed policy metadata or downstream manifests with real usage snippets
needs its published snippets reviewed. Only the package version is retained: a
dependency requirement in the same fence still moves when it names a bumped
crate; see
[section 6](#6-review-documentation-snippets-for-over-broad-rewriting).

`lading publish --live` also requires a clean working tree by default, because
an uploaded crate version cannot be replaced and would not match any commit.
Dry runs keep the previous permissive default. A release job that published
from a dirty tree must now commit or stash its changes, or pass
`--no-forbid-dirty`; see
[section 7](#7-pass---no-forbid-dirty-when-a-live-release-must-run-from-a-dirty-tree).

`lading publish` also gains the optional `--expect-digests PATH`, which checks
each archive against a `sha256sum`-format file (refusing a packaged archive
that differs before publication, and detecting a difference in the uploaded
archive only after the upload) and passes `--locked` to cargo. Nothing changes
unless it is given; see
[Checking archives against recorded digests](users-guide.md#checking-archives-against-recorded-digests).

`lading publish --record-digests PATH` writes that file. It is additive and
changes nothing unless given: it stages and rewrites the workspace as a publish
does, runs one `cargo package` over every publishable crate, writes the digests
and uploads nothing. It cannot be combined with `--live` or `--expect-digests`;
see
[Recording the expected digests](users-guide.md#recording-the-expected-digests).

The number is derived rather than announced: 0.3.1 is the most recent release,
and a breaking change under pre-1.0 semantic versioning advances the minor
component, so the next final tag from this tree is 0.4.0. The documented
release procedure defers a final 0.x release until cuprum 0.2.0 final is
available, so the bump confinement change ships first in the `0.4.0b1`
pre-release; the migration content below applies to both. If the floor change
is scheduled into a later release, the content below applies to that release
unchanged.

The release is the first whose wheel is built under 3.14, and the first whose
package metadata refuses an older interpreter. Both follow from the same
decision, recorded below.

## Who is affected

| Your environment                                                       | Action required                                               |
| ---------------------------------------------------------------------- | ------------------------------------------------------------- |
| CPython 3.14 or later, confined workspace                              | None, unless a crate needs Git-aware selection.               |
| CPython 3.14 or later, script reads diagnostics from stdout            | Required: read diagnostics from stderr instead.               |
| CPython 3.14 or later, symlinked member or escaping documentation glob | Required: make the member or glob real, or remain on 0.3.1.   |
| CPython 3.14 or later, unreadable documentation file                   | Required: make the file readable and decodable.               |
| CPython 3.14 or later, symlinked or non-regular README target          | Required: replace it with a regular file.                     |
| CPython 3.14 or later, hard-linked write target                        | Required: replace it with an independent copy of the file.    |
| CPython 3.14 or later, invalid configured lockfile manifest            | Required: make it an existing, confined `Cargo.toml`.         |
| CPython 3.14 or later, invalid implicit member manifest                | Required: make the path dependency real and regular.          |
| CPython 3.14 or later, Cargo lockfile-path override                    | Required, with regeneration enabled: unset the variable.      |
| CPython 3.14 or later, guide with unrelated or versionless TOML fences | Review: the guide's package versions are no longer rewritten. |
| CPython 3.14 or later, live publish from a dirty tree                  | Required: commit or stash, or pass `--no-forbid-dirty`.       |
| CPython 3.13                                                           | Required: upgrade the interpreter, or remain on 0.3.1.        |
| CPython 3.12 or earlier                                                | Required: upgrade the interpreter; 0.3.1 required 3.13.       |

_Table 1: Required action by interpreter version and workspace shape._

Three changes require action. The interpreter floor requires an environment
migration. A workspace that relies on a symlinked member or an escaping
documentation glob must be corrected, as described under
[Bump confinement preflight](#1-make-bump-write-targets-confined-and-regular);
such a workspace fails the same way on any interpreter. A script that reads
diagnostics from stdout should read stderr instead, because diagnostics moved
there. The staging default is a behaviour change instead: a project whose
packaged files must keep Git-aware selection sets `stage_exclude = []`.
[Publish staging exclusions](#publish-staging-exclusions) describes the
consequence for packaged files. A project pinned to a Lading version through a
lockfile keeps that version until the lockfile is regenerated, so the floor
bites when the pin is moved rather than when this release is published.
Documentation snippets deserve a review rather than a required edit: the
narrower documentation pass described in
[section 6](#6-review-documentation-snippets-for-over-broad-rewriting) leaves
the package version in a snippet that does not name a bumped crate unchanged;
an eligible dependency requirement in that snippet can still move.

## 1. Make bump write targets confined and regular

`lading bump` now validates the complete write plan before changing anything. A
workspace that relied on any of the following now fails with exit status 1 and a
`Preflight error:` diagnostic:

- A member reachable only through a symlinked directory below the workspace
  root. Make the member path real, or move the member into the workspace.
- A documentation glob that escapes the workspace, such as
  `../outside/README.md`. Narrow the glob to the workspace.
- A selected documentation file that cannot be read or decoded. Previously it
  was skipped with a warning.
- A workspace README or adopted crate README that is a symlink or a
  non-regular file.
- A manifest, documentation file, README, or lockfile target that is a hard
  link (a file with more than one directory entry), even when every link stays
  inside the workspace. A write through one name would leave the others stale,
  so replace the target with an independent copy of the file.
- A path dependency inside the workspace whose `Cargo.toml` is a symlink,
  missing, or not a regular file. Cargo treats such a dependency as an implicit
  workspace member; make the path real and give it a regular `Cargo.toml`.
- A configured `bump.lockfile_manifests` entry that is absolute, traverses
  upwards, is missing, is a symlink, or is not named `Cargo.toml`. This
  validation applies when lockfile regeneration is enabled; a run with
  `--no-rebuild-lockfiles` ignores configured entries.
- A non-empty `CARGO_RESOLVER_LOCKFILE_PATH` in the environment, or a
  `resolver.lockfile-path` in a Cargo configuration file, including a file
  pulled in through that configuration's `include` entries. This applies when
  lockfile regeneration is enabled; `--no-rebuild-lockfiles` checks neither
  route. Unset the variable and remove the setting from every configuration
  file Cargo would read.

The guarantee is validation before mutation. A failure during an actual write
or Cargo invocation is not rolled back, and a concurrent process that changes a
path after validation is not defended against.

## 2. Fix lockfile manifests and Cargo overrides

Configured lockfile manifests are resolved to the effective workspace root
Cargo reports. A manifest that belongs to the outer workspace now reports the
outer `Cargo.lock` instead of an adjacent file; only a standalone nested
workspace keeps its own adjacent lockfile. A dry run still writes nothing, and
discovery now runs `cargo metadata --no-deps`, which leaves a missing or stale
lockfile untouched.

A same-version rerun makes no manifest changes and therefore skips lockfile
regeneration, but an enabled rebuild still validates every configured lockfile
manifest and destination before any file is written. Repair a single failed
manifest with `cargo update --workspace --manifest-path <manifest>`; a
multi-manifest failure also prints that repair command for each listed
manifest. Run the command from the workspace root, or pass an absolute manifest
path, because a relative path resolves against the shell's current directory.

## 3. Implement the lockfile repository port

A custom `LockfileRepository` supplied through
`BumpOptions.lockfile_repository` must implement `plan_lockfiles` and
`regenerate_planned`. The older `resolve_lockfile_paths` and
`regenerate_lockfiles` methods remain available for callers that supply a
manifest tuple directly, but they alone no longer satisfy the port. Call
`plan_lockfiles` whenever regeneration is enabled, because bump validates
configured destinations before writing, and call `regenerate_planned` only when
a manifest changed.

### Before

<!-- tested-example: migration-lockfile-port-before -->
```python
class Repository(Protocol):
    def resolve_lockfile_paths(self, manifests): ...
    def regenerate_lockfiles(self, manifests): ...
```

### After

<!-- tested-example: migration-lockfile-port-after -->
```python
class Repository(Protocol):
    def plan_lockfiles(
        self,
        workspace_root: Path,
        lockfile_manifests: cabc.Sequence[str],
    ) -> LockfilePlan: ...

    def regenerate_planned(self, plan: LockfilePlan) -> tuple[Path, ...]: ...
```

## 4. Read diagnostics from stderr

Lading constructs its command-line application with an explicit result action,
so its own dispatcher owns printing and exit codes instead of delegating them
to the argument parser. Two observable consequences matter to scripts:

- Error diagnostics — an unknown subcommand, an invalid argument value, or a
  missing required option — are written to **stderr**. Earlier releases
  rendered these panels on stdout.
- A command summary stays on **stdout** and is printed once as plain text,
  unwrapped by the terminal width and without colour codes.

A script that captured both streams together sees no change in meaning. A
script that read error text from stdout must read stderr instead. The complete
contract, including the exit-status table, is in
[Output streams and exit codes](users-guide.md#output-streams-and-exit-codes);
the decision is recorded in
[ADR-011](adrs/adr-0011-cyclopts-4-cli-result-and-diagnostic-boundary.md).

## 5. Upgrade to CPython 3.14

Upgrade the interpreter first, then the package, so that the installer's
constraint is satisfied at the moment it is checked.

The first release carrying the bump confinement change is the `0.4.0b1`
pre-release. Install it explicitly, because a plain version specifier does not
select a pre-release:

<!-- tested-example: migration-upgrade-uv-prerelease -->
```bash
# Substitute the tool that manages your interpreter.
uv python install 3.14
uv python pin 3.14

# Then move the package itself, selecting the pre-release.
uv add lading==0.4.0b1
```

A project using `pip` and a virtual environment follows the same order:

<!-- tested-example: migration-upgrade-pip-prerelease -->
```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install lading==0.4.0b1
```

On Windows, create the environment with the launcher:

<!-- tested-example: migration-create-venv-windows -->
```text
py -3.14 -m venv .venv
```

Then run the environment's interpreter, which is `.venv\Scripts\python`:
`.venv\Scripts\python -m pip install lading==0.4.0b1`.

Once the final `0.4.0` release is available, the same commands with
`lading==0.4.0` move an installation to it; the final release carries the same
bump confinement behaviour.

If the interpreter cannot be moved yet, pin Lading below the floor and defer
the upgrade. That defers the confinement fix too: on 0.3.1 a symlinked member,
a symlinked manifest, or an escaping documentation glob can still make a bump
write outside the workspace, and an invalid configured lockfile manifest can
still fail after manifests were rewritten. There is no scheduled defect fix
waiting in 0.4.0 beyond that safety boundary, but a workspace in one of those
shapes should be corrected, or migrated, before the interpreter moves:

<!-- tested-example: migration-defer-upgrade -->
```bash
uv add 'lading<0.4.0'
```

## 6. Review documentation snippets for over-broad rewriting

`lading bump` used to assign the target version to `[package].version` and
`[workspace.package].version` in every TOML fence it could parse. The
documentation pass now replaces a version only when the fence's
`[package].name` names a bumped, non-excluded crate and the existing value is a
string. It never inserts a version key, never replaces
`version.workspace = true` or another non-string value, and never re-versions
an unrelated example manifest.

Dependency requirements are rewritten independently of that package gate, but
their identity rule also changed in this release. A documented dependency is
identified by its `package` field when that field is present, and by its key
when the field is absent. A renamed dependency such as
`config_layer = { package = "ortho_config", version = "0.9.0" }` moves to the
target version when `ortho_config` is itself being bumped; otherwise the entry
is unchanged. A key that shares a bumped crate's name but renames another
package is no longer rewritten unless that other package is itself being
bumped. The pass visits the top-level `[dependencies]`, `[dev-dependencies]`,
and `[build-dependencies]` tables, their `[workspace.*]` counterparts, and
`[target.<spec>.*]` tables. An entry whose `package` field is present but empty
or not a string has no identity and is skipped.

A guide that documents a downstream application keeps that application's own
version:

<!-- tested-example: migration-docs-unrelated-package -->
```toml
[package]
name = "my-app"
version = "0.1.0"
```

A guide that documents a bumped crate's own manifest still moves to the target
version:

<!-- tested-example: migration-docs-eligible-package -->
```toml
[package]
name = "alpha"
version = "0.1.0"
```

`[workspace.package]` follows the same gate. A fence that documents only a
virtual workspace root has no `[package].name` to identify it, so its
`[workspace.package].version` is left unchanged. A virtual manifest has no
`[package]` table by definition, so this fence cannot satisfy the gate without
describing a different workspace shape; maintain its documented version by
hand. A root manifest that is also a package carries `[package].name`, and both
of its versions are rewritten when that crate is bumped and both are standard
table sections. An inline `workspace = { package = { version = ... } }` table
is not traversed, so its version stays as written.

## 7. Pass --no-forbid-dirty when a live release must run from a dirty tree

`lading publish --live` now requires a clean working tree by default. A live
upload from uncommitted changes is irreversible: the version cannot be
replaced, only yanked, and the uploaded crate will not match any commit or tag.
The command therefore fails before the pre-flight and lists the dirty paths
relative to the repository root. A dry run keeps the previous permissive
default, where rehearsing uncommitted work is useful.

An explicit `--forbid-dirty` still forces the check in either mode. An explicit
`--no-forbid-dirty` allows a live publish from a dirty tree, logs one WARNING,
and passes `--allow-dirty` to `cargo package` and `cargo publish`. The flag is
the only way to restore the pre-0.4.0 live default; there is no environment
variable or `lading.toml` key for it.

A release job that intentionally publishes before committing, or that relied on
the previous default, must add `--no-forbid-dirty` or commit and push its
changes first. When the outstanding changes include untracked files, stash them
with `git stash --include-untracked`; a plain `git stash` leaves them in the
working tree and the guard still fails. A workspace that is not a Git
repository cannot prove its tree clean, so a guarded live publish fails there
with git's own diagnostic; a dry run is unaffected unless it also passes
`--forbid-dirty`.

## 8. Opt in to Cargo install command rewriting

Lading 0.4.0 adds `[bump.documentation].command_languages`. It is new in 0.4.0,
and it defaults to `[]`, so existing configurations keep their previous
behaviour. When set, `lading bump` also rewrites versions in `cargo add`,
`cargo install`, and `cargo binstall` commands inside fences whose language is
listed. See
[Cargo install command rewriting](users-guide.md#cargo-install-command-rewriting)
for the recognized forms and their limits.

## What changed

The requirement in the package metadata moved:

<!-- tested-example: migration-requires-python-floor -->
```text
# 0.3.1
Requires-Python: >=3.13

# 0.4.0
Requires-Python: >=3.14
```

Because `Requires-Python` is enforced by the installer, an attempt to install
the 0.4.0 wheel under 3.13 fails before any file is written:

<!-- tested-example: migration-old-interpreter-error -->
```console
$ python3.13 -m pip install lading-0.4.0-py3-none-any.whl
ERROR: Package 'lading' requires a different Python: 3.13.x not in '>=3.14'
```

That refusal is the intended behaviour rather than a packaging accident. It
replaces the alternative — installing successfully and then failing at import
or during a run — with a message that names the constraint.

## Bump dry-run documentation diff

Lading 0.4.0 adds an opt-in `--diff` flag to `lading bump`. With `--dry-run`,
it appends a unified diff of each documentation file the bump would rewrite, so
a version bump can be reviewed before it edits free-form snippets. The default
dry-run output is otherwise unchanged.

<!-- tested-example: migration-bump-diff -->
```bash
lading bump 1.2.3 --dry-run --diff
```

`--diff` requires `--dry-run`; a live run rejects it with
`--diff requires --dry-run`. Coverage is documentation files only, and the diff
is human-readable rather than a `git apply` patch. See
[Step 2: Bump versions](users-guide.md#2-bump-versions) for the full layout.

The Python function `lading.cli.bump` is an internal CLI adapter rather than
part of the published Python surface. Its flags are now passed as a `BumpFlags`
bundle; that internal change is not a library migration.

Also, before writing anything, `lading bump` now validates the complete write
plan (manifests, documentation, adopted READMEs, and lockfile destinations) and
rejects any target that escapes the workspace or is not a regular file. See
[Confinement preflight](users-guide.md#confinement-preflight).

## Why the floor moved

Lading's lint and typecheck gateways evaluate the source against a single
declared baseline: Ruff's `target-version`, Pylint's `py-version`, the managed
interpreters `uv tool run` provisions, and the type checker's
`--python-version` all derive from one `PYTHON_BASELINE` value in the
`Makefile`. The gateways parse and analyse the code as 3.14, and the toolchain
runs on a 3.14 interpreter.

Supporting 3.13 in the metadata while checking against 3.14 would advertise a
version nothing in the project verifies.
[Linting workflow](developers-guide.md#linting-workflow) in the developer's
guide records how the baseline is declared and mirrored;
[Supported Python versions](users-guide.md#supported-python-versions) states
the floor for users.

## Publish staging exclusions

`lading publish` copies the workspace into a staging directory before
packaging. 0.4.0 adds the optional `publish.stage_exclude` key: an array of
workspace-relative glob patterns naming entries the copy leaves out. Its
default is `[".git"]`, so the staged tree is no longer a Git checkout.

Leaving `.git` behind removes most of the cost of staging a large repository,
but it also changes how Cargo selects files for a package. With no Git metadata,
`cargo package` does not consult the repository's `.gitignore` and writes no
`.cargo_vcs_info.json`. When the manifest does not set `include`, Cargo skips
dot-named entries. When the manifest sets `include`, Cargo packages each
dot-named entry that the list names. Cargo also always packages the file named
by `license-file`, even when it is dot-named and `include` does not name it. A
file that Git ignores without a leading dot — a local database, or a settings
module — is therefore packaged unless the configuration excludes it, and a
Git-ignored settings file is packaged when the manifest sets no `include` list,
unless its `exclude` list keeps it out. To exclude one, either narrow `include`
so it omits the file, or remove it with `stage_exclude`, before a live publish.
Setting `include` makes Cargo ignore `exclude` entirely, so preserve the
exclusion behaviour with negated patterns in the new list instead of copying
entries across: an existing `exclude = ["secret.env"]` becomes
`include = ["**", "!.*", "!secret.env"]`, where `!.*` keeps hidden files such as
`.env` out. Audit any such file that sits inside a publishable crate before
relying on the default. The source checkout still applies Git-aware selection,
so check the file list on the staged tree: run `lading publish --keep-staging`
in dry-run mode, which logs the retained path, and run `cargo package --list`
in that staged crate. The default rules for `include` and `exclude` are
described in the
[Cargo manifest documentation](https://doc.rust-lang.org/cargo/reference/manifest.html#the-exclude-and-include-fields).
A live publish that stages without `.git` logs a warning before copying,
because an upload cannot be undone.

Projects that do not publish are unaffected. To keep the 0.3.x behaviour for a
workspace whose root contains a `.git` directory and depends on Git-aware
selection, set:

<!-- tested-example: migration-staging-exclude-opt-out -->
```toml
[publish]
stage_exclude = []
```

An empty list copies `.git` and every other file again, restoring Git-based
file selection and VCS provenance when a `.git` directory sits at the workspace
root, at the cost of the copy time the default avoids. A workspace nested
inside a parent repository never receives the parent's `.git`, so the opt-out
does not restore Git-aware selection there. Programmatic callers of
`staged_workspace` or `prepare_workspace` opt out the same way, by passing
`stage_exclude=()`; see
[Programmatic publish staging](users-guide.md#programmatic-publish-staging).
Excluding a path that would remove a required manifest is rejected before
staging begins.

See [Staging exclusions](users-guide.md#staging-exclusions) for the pattern
rules.

## Publish outcome reporting

`lading publish` now reports one outcome per planned crate. The behaviour is
additive: Cargo arguments, exception types, and the publish result are
unchanged, and a run that records no metrics still emits no metrics summary.

Scripts that parse `lading publish` log lines should note the new text. Each
per-crate line now carries `name@version` instead of a bare crate name, and
names a registry only when Cargo's own success line reports one:

<!-- tested-example: migration-publish-outcome-log-lines -->

```plaintext
INFO: Successfully published crate ortho_l10n@0.10.0 to registry crates-io (1/5) in 3.8s
WARNING: Crate alpha@0.1.0 is already published at registry unknown; skipping
```

A dry run, an already-published skip, and a failure say `registry unknown`,
because lading never passes `--registry` and none of those paths carries
trustworthy evidence of the target. Do not infer `crates-io` from the previous
omission.

Each run also ends with a summary, at `INFO` on success and `ERROR` on failure,
and records one `publish.crate` counter per planned crate. Pass
`--summary-json PATH`, or set `LADING_SUMMARY_JSON`, to write the same summary
as a JSON report for release automation. See
[The end-of-run outcome summary](users-guide.md#the-end-of-run-outcome-summary)
and [Writing the summary as JSON](users-guide.md#writing-the-summary-as-json).

`SIGTERM` and hard termination stop the process before the summary is written,
and a CLI workspace-discovery failure happens before the publish command runs;
neither can produce a summary or `publish.crate` series.

## Live publish registry credentials

`lading publish --live` now checks that a registry token can be resolved before
it runs the pre-flight, so a misconfigured `CARGO_HOME` fails with exit code 1
before any build, staging, or packaging work instead of after it. The failure
names every source it checked for the failing crate and the effective
`CARGO_HOME`; a successful check logs the source and never the token. A
configured credential provider that lading cannot check without invoking it is
reported by name and deferred to Cargo, so a publish is not failed merely
because a provider might supply the token. A relative `CARGO_HOME` cannot be
proved absent before staging, so it warns, records the result as
`indeterminate`, and continues. Dry runs are unchanged, and the check records a
new `publish.credentials.check` counter labelled by `outcome` and `source`.

See
[Registry credentials for a live publish](users-guide.md#registry-credentials-for-a-live-publish)
and [ADR-0013](adrs/adr-0013-check-live-publish-registry-credentials.md).

## Staying on 0.3.1

The 0.3.1 wheel remains available from its tagged release and continues to work
on 3.13. This release does not withdraw it, and no part of 0.4.0 changes its
behaviour retroactively. Treat 0.3.1 as the supported version for a 3.13
environment, and migrate when the interpreter moves.

## What does not need to change

A workspace whose members are real directories, whose write targets are regular
independent files, and which sets no lockfile override needs no change. A
workspace that does not configure `bump.manifest_rewrites` keeps its previous
rewrite behaviour. Every live bump, whether or not rewrites are configured,
takes the per-workspace write lock from planning through commit and lockfile
regeneration, so the account needs a passwd entry with a writable home or a
provisioned private account-owned lock directory; dry runs take no lock. See
[Rewriting configured non-member manifests](users-guide.md#rewriting-configured-non-member-manifests)
for the lock location and repair guidance. Command summaries still go to
stdout, and a script that captured both streams together sees no change in
meaning. A documentation guide needs no change when it does not configure
`bump.documentation.globs`. A guide that does configure them needs review when
any fence relied on the previous pass inserting or rewriting a package version:
a fence that names a bumped crate must already declare a string `version`, and
a virtual-root `[workspace.package]` fence is always reviewed because its
version is no longer updated automatically; see
[section 6](#6-review-documentation-snippets-for-over-broad-rewriting).

## Migration checklist

- [ ] Upgrade to CPython 3.14 or later.
- [ ] Read command diagnostics from stderr instead of stdout.
- [ ] Make any member reachable only through a symlinked directory a real path.
- [ ] Narrow escaping documentation globs to the workspace.
- [ ] Make selected documentation files readable and decodable.
- [ ] Replace symlinked, non-regular, or hard-linked write targets with
      independent regular files.
- [ ] Make in-workspace path dependencies real directories with a regular
      `Cargo.toml`.
- [ ] Fix or remove configured `bump.lockfile_manifests` entries.
- [ ] Unset `CARGO_RESOLVER_LOCKFILE_PATH` and remove any
      `resolver.lockfile-path` setting Cargo would read.
- [ ] Implement `plan_lockfiles` and `regenerate_planned` on any custom
      lockfile repository.
- [ ] Review documentation TOML snippets for version rewrites that relied on
      the broader documentation pass.
- [ ] Commit or stash changes before a live publish, or add
      `--no-forbid-dirty` to a release job that must publish from a dirty tree.
- [ ] Opt in to `[bump.documentation].command_languages` to rewrite versions
      in Cargo install command fences.
- [ ] Run `lading bump --dry-run` on the migrated workspace before bumping.
- [ ] Ensure a live `lading publish` can resolve a registry token, or expect
      the new pre-flight credential failure. A deferred credential provider is
      not a failure: the check reports it and lets Cargo invoke it.

The affected-reader table above lists the same work by workspace shape.
