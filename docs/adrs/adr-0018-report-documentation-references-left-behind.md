# ADR-018: Report documentation references the bump pass leaves behind

## Status

Proposed.

## Date

2026-12-14

## Context and problem statement

`lading bump` rewrites version references inside documentation files selected by
`[bump.documentation].globs`. The rewrite is intentionally narrow: it edits
version strings inside TOML fences and, when `command_languages` is configured,
inside `cargo add`, `cargo install`, and `cargo binstall` commands. Everything
else — release URLs, prose, YAML and JSON snippets that show tool output — is
left alone, because some of those shapes record history that must not move.

The reporting did not distinguish those cases. While bumping `leynos/netsuke`
from `0.1.0-beta4` to `0.1.0` with lading 0.4.0b1, `README.md` and
`docs/users-guide.md` held 27 references to the previous version between them.
None was in a TOML fence and none was a Cargo command, so the pass rewrote
nothing, and `--dry-run --diff` printed:

```console
Documentation diff:
No documentation changes.
```

Both sentences are true of the fences the pass scans. Together they read as
"the documentation is up to date", which was false: 27 lines still needed a
human decision. Issue #452[^1] records the reproduction.

A second reporting gap appeared in the same run. When a bump finds every
manifest already at the target version, it prints
`No manifest changes required; all versions already <version>.` and stops. A
re-run is the natural way to check whether a partly applied bump is complete,
so the reader needs to know whether the documentation and lockfile stages still
ran.

## Decision drivers

- The tool must not imply a file is current when references to the previous
  version remain in it.
- Some of those references must change with the release and some must not, so
  the tool must not rewrite them. It must only disclose them.
- A maintainer must be able to acknowledge a retained reference once, without
  rewriting prose into an unnatural shape.
- The advisory must not change the rewrite, the confinement preflight, the
  plan-before-mutation guarantee, or lockfile regeneration.
- The established summary, its snapshots, and the ADR-014 diff contract must
  keep their meaning.

## Options considered

### Option A: Rewrite the remaining shapes automatically

Extend the rewrite to release URLs, prose sentences, and YAML or JSON values.
This removes the manual review entirely, but it also rewrites history: "the
v0.1.0-beta4 MSI installed to …" would become a false statement. No mechanical
rule can tell a stale reference from a recorded one.

### Option B: List the survivors and let a human decide

After the pass, scan each selected file's proposed text for the previous
version and report each surviving `path:line`. Acknowledge a retained reference
with the existing `<!-- lading: no-bump -->` marker. Rewrite nothing new.

### Option C: Report only under a new flag

Add an opt-in flag that lists the survivors. This preserves the default output
byte-for-byte, but the failure mode in issue #452 is that an operator does not
know to ask. A flag that must be remembered is not a remedy for an unnoticed
silence.

| Topic                     | Option A | Option B | Option C |
| ------------------------- | -------- | -------- | -------- |
| Stale references resolved | Yes      | By hand  | By hand  |
| History preserved         | No       | Yes      | Yes      |
| Works without being asked | Yes      | Yes      | No       |
| Risk of a false statement | High     | None     | None     |

_Table 1: Trade-offs between the advisory options._

## Decision outcome / proposed direction

Adopt Option B.

The documentation pass runs over the selected files once, as it does today, and
returns one record per selected file — including files it did not change — plus
the surviving references and the number of files examined. The scan reads the
**proposed** text, so a reference the rewrite already edited is gone, and only
genuine survivors are reported.

The previous versions are the distinct `package.version` values of every
non-excluded workspace crate in the graph loaded before the bump, minus the
target version. An excluded crate keeps its version, so its version is not a
previous version. A same-version re-run therefore has no previous version and
reports nothing. That is a real limitation rather than a clean bill of health:
after a live bump the manifests carry the target, so a surviving prose
reference can no longer be recovered by a re-run. Retain the first report, or
search the selected files for the old version by hand, when a bump is reviewed
after the fact.

Matching is whole-token. A `v` or `V` prefix is accepted; a longer version, a
pre-release or build-metadata suffix, and a fourth numeric component are not.
Each line is reported once per version it names, sorted by path, line, and
version.

A line is acknowledged — and therefore exempt — when it carries the marker,
when it directly follows a marker-only line, or when it lies inside a fence
whose pre-fence comment run carries the marker. The fence association reuses
the exact rules the rewrite applies, so a protected fence is also protected
from the advisory. The marker-only form matches the documented fence
convention, where the marker sits on its own line above what it acknowledges.

The report renders after the change list, in live and dry runs:

```console
Remaining references to 0.1.0-beta4 (review by hand):
- README.md:3
- README.md:5
```

Line numbers describe the documentation pass's own proposal, which is what a
dry run's `--diff` already shows. A dry run therefore reports prospective line
numbers. A live run reports the numbers in that proposal too, and a later stage
that replaces the same path — a transposed crate README, for example — can
shift them or remove the text they pointed at, so the advisory always describes
the documentation pass's proposal rather than the file's final contents.

The no-diff sentence becomes
`No TOML fence or Cargo command needed updating in N documentation file(s).` It
names only the checks the pass actually performs: TOML fences are always
scanned, and Cargo commands only for the configured `command_languages`. When
`command_languages` is empty, a selected file can still hold a command naming
the previous version; the advisory reports it through the same scan instead of
the sentence claiming otherwise.

The no-change message gains the stage disclosure a re-run needs:

```console
No manifest changes required; all versions already 1.2.3. Documentation pass
checked 2 file(s); lockfile regeneration skipped because no manifest changed.
```

The lockfile clause distinguishes `skipped because no manifest changed` from
`disabled` and from a run that reported destinations. The documentation clause
is omitted only when `documentation_checked is None`, which marks a caller that
never ran the pass. A pass that ran and selected no file reports
`Documentation pass checked 0 file(s);` and the lockfile clause, so a workspace
whose globs match nothing still discloses that the pass ran.

The advisory adds no configuration key, command-line flag, dependency, or
persisted state. It cannot fail: text is arbitrary UTF-8 and versions are
already validated by the command line, so an unmatched scan simply yields no
hits.

## Goals and non-goals

- Goals:
  - Make the surviving references visible without being asked for.
  - Preserve every rewrite decision, including the historical-reference cases
    that motivated a narrow pass.
  - Give a retained reference a one-line acknowledgement.
  - Say what the pass checked, and whether the documentation and lockfile
    stages ran on a same-version re-run.
- Non-goals:
  - Rewriting release URLs, prose, or non-TOML snippets.
  - Deciding which references are stale.
  - Machine-readable output. No consumer has defined a schema, as ADR-014 also
    recorded.
  - Diffing or rewriting anything outside the selected documentation files.

## Known risks and limitations

- A file whose previous version is unavailable — for example, because its
  manifest was edited by hand before the bump — cannot seed the advisory. The
  report is silent in that case rather than guessing.
- A repository that deliberately quotes many old versions in prose will see a
  long list. The marker is the supported way to acknowledge each one, and the
  users' guide documents it.
- The advisory reports references in the proposed text only. A version that
  appears solely inside a fence the rewrite changed is not a survivor and is
  not reported.
- Line numbers are proposed-text numbers. A later stage that replaces a
  documentation file — a transposed crate README, for example — can shift text
  after the advisory was computed, and the advisory still describes the
  documentation pass's proposal.

## Architectural rationale

The change keeps the bump pipeline's prepare-then-commit shape. The advisory is
a pure function of the proposed text, the previous versions, and the marker
rules; it holds no state and performs no I/O. Reporting metadata travels
alongside the write categories rather than inside them, so the summary, the
advisory, and the stage disclosure can each change without disturbing the
plan-before-mutation guarantee.

## Amendments

None.

[^1]: <https://github.com/leynos/lading/issues/452>
