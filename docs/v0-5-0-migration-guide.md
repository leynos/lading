# Migration guide: v0.4.0 to v0.5.0

## Who should read this

Maintainers of workspaces that configure `[bump.documentation]` and want to
keep historical examples at their published versions should read this guide.
Lading 0.5.0 adds two optional controls to the bump documentation pass:
`[bump.documentation].exclude` globs and a per-fence `<!-- lading: no-bump -->`
marker. It also adds an optional formatter for adopted READMEs,
`[bump.readme].format_command`. A workspace that keeps its existing
configuration needs no change.

## Impact at a glance

| Priority | Area                | What to do                                                  |
| -------- | ------------------- | ----------------------------------------------------------- |
| Optional | Documentation files | Select a tree in `globs` and subtract files with `exclude`. |
| Optional | Individual fences   | Mark a fence with `<!-- lading: no-bump -->`.               |
| Optional | Adopted READMEs     | Set `format_command` and pass `--trust-readme-formatter`.   |

_Table 1: Obligations when moving from v0.4.0 to v0.5.0._

## 1. Exclude documentation files

Before 0.5.0, the only way to keep a file out of the documentation pass was to
leave it out of every `globs` pattern. A workspace that wanted coverage of new
documentation had to select a tree, and historical migration guides were then
rewritten on every release. The usual workaround was to list each document
individually, which silently stopped bumping newly added files.

### Before: documents listed individually

<!-- tested-example: migration-docs-exclude-before -->

```toml
[bump.documentation]
globs = ["README.md", "docs/guide.md", "docs/v0-1-0-migration-guide.md"]
```

### After: tree selected with exclusions

<!-- tested-example: migration-docs-exclude-after -->

```toml
[bump.documentation]
globs = ["README.md", "docs/**/*.md"]
exclude = ["docs/*-migration-guide.md"]
```

`exclude` uses the same glob syntax and confined, non-following expansion as
`globs`, and is applied after the inclusion expansion. An unmatched pattern is
a no-op. A pattern that matches only a directory excludes nothing beneath it;
use `docs/archive/**/*.md` rather than `docs/archive` to exclude a tree. An
excluded file is not read, so a file that cannot be decoded no longer needs to
be removed from `globs` to keep the bump working.

Lading 0.4.0 rejects this key as unknown; see
[Common errors and fixes](#common-errors-and-fixes).

## 2. Protect an individual fence

A migration guide can stay in the documentation pass while one of its fences
keeps an older version. Put the marker in a comment immediately before the TOML
fence.

### Before: unprotected fence

<!-- lading: no-bump -->

<!-- tested-example: migration-docs-marker-before -->

````markdown
```toml
[dependencies]
ortho_config = "0.9.0"
```
````

### After: protected fence

<!-- tested-example: migration-docs-marker-after -->

````markdown
<!-- lading: no-bump -->
```toml
[dependencies]
ortho_config = "0.9.0"
```
````

A protected fence is copied from the original source, so the version, marker,
indentation, closing fence, and final newline are unchanged. Like any
documentation rewrite, the file is written with LF line endings when the
original used CRLF, and the dry-run diff discloses that change. The fence is
not reported, and a file whose only fences are protected is not written at all.
The marker is case-sensitive, tolerates whitespace inside the comment, and is
associated through the run of HTML comments directly before the fence at the
same nesting level. A blank line is allowed; prose, a heading, other HTML,
another fence, or a list or block-quote boundary breaks the association.

Both controls affect documentation rewriting only. Workspace README adoption
still copies the workspace `README.md` into every crate that sets
`readme.workspace = true`, and a protected fence in that README is copied in
its original form.

## 3. Format adopted READMEs

`[bump.readme].format_command` runs a formatter on each README that a bump
adopts. A workspace without the key needs no change. A workspace that sets it
must pass `--trust-readme-formatter` to every bump, dry runs included:

<!-- tested-example: migration-readme-formatter-trust -->

```bash
lading bump 1.2.3 --trust-readme-formatter
```

The [users' guide](users-guide.md#bumpreadme) gives the rules the command must
follow.

## What does not need to change

Existing `globs` lists keep working unchanged. The `[bump]`, `[publish]`, and
`[preflight]` keys keep their meaning, and a configuration that does not use
`exclude` or the marker behaves exactly as it did in 0.4.0. No migration is
required to keep existing behaviour.

## Migration checklist

- [ ] Select the documentation tree in `globs` if documents were listed
  individually.
- [ ] Add `exclude` patterns for files that must keep their published examples.
- [ ] Mark individual before and after fences with
  `<!-- lading: no-bump -->`.
- [ ] Run `lading bump <version> --dry-run --diff` and inspect the diff for
  changes to protected fences or excluded files.
- [ ] Confirm that excluded migration guides and protected fences are unchanged.

## Common errors and fixes

- **Error:** `Unknown bump.documentation option(s): exclude.`
  - **Fix:** Upgrade to lading 0.5.0. If the workspace must keep running lading
    0.4.0, remove `exclude` and leave the affected files out of `globs`.
- **Symptom:** a protected fence still changes after a bump.
  - **Fix:** Check that the comment is immediately before the fence or
    separated only by blank lines. Prose, a heading, other HTML, another fence,
    or a list or block-quote boundary ends the association.
- **Symptom:** a newly added document is not bumped.
  - **Fix:** Confirm that `globs` selects the tree rather than a fixed list of
    files, and that no `exclude` pattern matches the new file.
