# Migration guide: v0.4.0 to v0.5.0

Lading 0.5.0 adds two optional controls to the bump documentation pass:
`[bump.documentation].exclude` globs and a per-fence `<!-- lading: no-bump -->`
marker. Both are additive. A configuration that does not use them keeps its
previous behaviour, and a workspace that lists documents individually in
`globs` needs no edit at all.

## Exclude documentation files

Before 0.5.0, the only way to keep a file out of the documentation pass was to
leave it out of every `globs` pattern. A workspace that wanted coverage of new
documentation had to select a tree, and historical migration guides were then
rewritten on every release. The usual workaround was to list each document
individually, which silently stopped bumping newly added files.

A configuration that lists documents one by one can keep doing so:

<!-- tested-example: migration-docs-exclude-before -->

```toml
[bump.documentation]
globs = ["README.md", "docs/guide.md", "docs/v0-1-0-migration-guide.md"]
```

To select the documentation tree instead, add an `exclude` list:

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

## Protect an individual fence

A migration guide can stay in the documentation pass while one of its fences
keeps an older version. Put the marker in a comment immediately before the TOML
fence:

<!-- tested-example: migration-docs-no-bump-marker -->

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
not reported, and a file whose only fences are protected is not written at
all. The marker is case-sensitive, tolerates whitespace inside the
comment, and is associated through the run of HTML comments directly before the
fence at the same nesting level. A blank line is allowed; prose, a heading,
other HTML, another fence, or a list or block-quote boundary breaks the
association.

Both controls affect documentation rewriting only. Workspace README adoption
still copies the workspace `README.md` into every crate that sets
`readme.workspace = true`, and a protected fence in that README is copied in
its original form.

## Compatibility

`exclude` and the marker were introduced in 0.5.0. Lading 0.4.0 rejects
`exclude` as an unknown `bump.documentation` key, and it has no equivalent for
the marker, so a workspace that must support both releases keeps excluded files
out of its `globs` until every consumer has upgraded.

No existing key changes meaning, and no migration is required to keep the
behaviour of an existing configuration.
