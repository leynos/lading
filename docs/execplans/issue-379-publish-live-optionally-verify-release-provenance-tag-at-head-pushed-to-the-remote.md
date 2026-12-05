# Verify release provenance before a live `lading publish`

This ExecPlan (execution plan) is a living document. The sections `Constraints`,
`Tolerances`, `Risks`, `Progress`, `Surprises & Discoveries`, `Decision Log`,
and `Outcomes & Retrospective` must be kept up to date as work proceeds.

Status: IN PROGRESS

## Purpose / big picture

`lading publish --live` uploads crates to crates.io. It checks that the working
tree is clean (opt-in), that tracked lockfiles are fresh, and that the
workspace compiles and tests. It does not check that the commit being published
is a released commit. A live publish from an untagged, local-only commit
therefore publishes crates.io versions whose source cannot be identified
publicly, which is exactly what happened while releasing `leynos/ortho-config`
v0.10.0: the operator tagged and pushed `v0.10.0` first, and lading would
equally have accepted an untagged commit.

After this change, an opt-in release-provenance check runs at the shared
`publish.run` boundary. Before the pre-flight, a live publish fails unless all
of the following blocking conditions hold:

- the root manifest declares a semantic version `X.Y.Z`;
- the tag rendered from `publish.provenance.tag_pattern` (default
  `v{version}`) exists locally and points at `HEAD`;
- the same tag exists on the configured remote (default `origin`) and peels to
  the same commit.

After the pre-flight, once the workspace graph has been discovered and the plan
built, the publish fails unless `HEAD` still names the commit the tag was
proved against; that guard runs immediately before staging.

A fourth check compares each publishable crate's version with the release
version, but it is advisory: a mismatch is logged as a warning and does not
stop the publish. Each check's result is logged, and each started check records
one `publish.provenance.check` counter. The feature is documented in the users'
guide, the design document, and the developer guide's metric table.

## Constraints

- The check is opt-in. `publish.provenance.require_tag` defaults to `false` and
  the flag defaults to "not supplied", so existing behaviour is unchanged.
- The check is live-only. A dry run never contacts a remote and never fails on
  provenance; when enabled it logs one INFO line and records no metric.
- The check runs independently of `--skip-preflight`: skipping the
  compilation-heavy pre-flight must not disable a publication-correctness guard.
- No environment variable backs the CLI flag. The configuration file and
  `--require-tag` / `--no-require-tag` are the only inputs.
- All Git calls go through the injected `CommandRunner` port. No new
  subprocess abstraction, and no direct `subprocess` use.
- Remote names only. URLs are rejected by configuration validation, so a
  remote's userinfo can never enter a log or an exception unmasked; the
  sanitizer is still applied because a remote can be an alias for a URL.
- No file may grow past the 400-line module ceiling (`AGENTS.md`, and the
  Pylint note that 28 files predate it).
- All prose uses en-GB-oxendict spelling.
- Public functions carry NumPy-style docstrings with executable examples;
  `pytest --doctest-modules` runs them.

## Tolerances

- Configuration validation errors are `ConfigurationError` and surface through
  the existing CLI configuration boundary with exit 1.
- Provenance failures are `PublishProvenanceError`, a subclass of
  `PublishPreflightError`, so the existing `publish` failure path reports the
  message with exit 1. If that path loses the message, add a handler.
- Missing, mismatched and operational outcomes stay distinct. A remote that
  cannot be reached is an operational error with exit 1, not a silent pass.
- Diagnostics are bounded and sanitized: URL userinfo is stripped, and detail
  text is truncated by line count and character count.

## Risks

- **Behaviour change for CI users who enable the flag.** Mitigation: the flag
  and the configuration default both disable the check.
- **Network access in `publish --live`.** Previously a live publish did not
  contact the remote before pre-flight (cargo publish itself does). Mitigation:
  the probe is bounded by HTTP low-speed options and a whole-invocation
  deadline in the command runner that terminates and reaps the child; it is
  documented and only runs when enabled.
- **Ref parsing differences between Git versions.** Mitigation: exact ref-name
  filtering, `--exit-code` semantics (2 means no match), and a real-Git
  integration test covering lightweight, annotated, and nested annotated tags.
- **Module-size ceiling.** `publish_plan.py` is already 417 lines. The
  selection helper the plan asks for cannot be added there safely, so the order
  resolution moves to a new `publish_plan_order.py` first.
- **Duplication gate** may flag the four near-identical check blocks; the
  implementation centralizes metric recording in one context manager.

## Progress

- [x] Task 1: configuration record, CLI flag, and decision resolver.
- [x] Task 2: release-version resolution, Git repository port and adapter,
      provenance policy, crate selection helper.
- [x] Task 3: wire the check into `publish.run` before the pre-flight.
- [x] Task 4: documentation and tests (unit, integration, orchestration, BDD).
- [x] Gates: `make check-fmt`, `make lint`, `make typecheck`, `make test`,
      `make markdownlint`, `make nixie` all pass on the candidate.
- [x] CodeRabbit agent reviews cleared across five rounds (8, 11, 8, 11 and
      4 findings); every finding was verified, addressed, and re-validated
      against the full gate suite.
- [ ] Draft PR opened; PR babysat to merge.

## Surprises & Discoveries

- `_VERSION_PATTERN` in `lading/cli_options.py` is private; the plan requires
  reusing it, so it becomes the public `VERSION_PATTERN`.
- The CLI reports `PublishPreflightError` through `main`'s fallback as
  `Unexpected error: <message>` with exit 1, so the message is not lost and no
  new handler is needed for `PublishProvenanceError`.
- The BDD "valid lading workspace" fixture already writes a real root
  `Cargo.toml` with `[workspace.package] version = "0.1.0"`
  (`_write_workspace_manifest`), so the provenance BDD scenario needs no new
  Given step for the version.
- **`git ls-remote` only emits the peeled `^{}` line when the pattern list
  also contains the peeled pattern.** Probing a real repository showed that
  `ls-remote --tags origin refs/tags/v1.0.0` returns only the tag object OID
  for an annotated tag, while adding `refs/tags/v1.0.0^{}` as a second pattern
  returns both lines. Without the second pattern the remote OID would be the
  tag object rather than the commit, and every annotated tag would be refused
  as a mismatch. The real-Git integration test pins all three shapes:
  lightweight, annotated, and nested annotated.
- The df12 Pylint tier requires a failure message on every `assert` (C9102);
  a mechanical message pass produced unreadable and in one case invalid
  f-strings, so the new assertions were written with handwritten messages.
- `ty` does not honour `# type: ignore[arg-type]`; a parametrized test that
  passes a deliberately wrong type needs a `typ.cast` or a dedicated test
  rather than a suppression comment.
- The duplication gate flagged the one-line `description` property shared with
  `publish_skip`. It moved onto `ProvenanceDecision`, whose body differs; a
  shared base class would have coupled two independent policy decisions for a
  one-line property.

## Decision Log

| Decision                                                                                              | Rationale                                                                                                                                                                                               |
| ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ProvenanceConfig` lives in `lading/config_publish_preflight.py`, re-exported from `lading/config.py` | The module already owns `PublishConfig`; `config.py` is 381 lines and adding the record there would breach the 400-line ceiling. All other publish config records follow the same pattern.              |
| Order resolution moves from `publish_plan.py` to `publish_plan_order.py`                              | Frees enough lines for `select_publishable_crates` to live in `publish_plan.py` as the plan requires, while keeping that module under the ceiling. No test references the moved private helpers.        |
| The remote tag's peeled OID must equal the local tag's commit OID                                     | "Exists on the remote" is weaker than "is the tag being published": a moved or re-tagged remote would publish different source. The extra comparison is free because the probe already returns the OID. |
| The resolver's explicit source is labelled `command-line`                                             | `PublishOptions.require_tag` is the CLI's forwarded tri-state. Documented that an in-process caller is labelled the same way, matching how `--skip-preflight` is described to operators.                |
| Crate version mismatches warn and never fail                                                          | Required by the plan: the version check reports the crates whose manifests do not carry the release version, which can legitimately happen in a workspace that versions crates independently.           |
| Metric outcomes are `passed`, `failed`, `warning`, and `error`                                        | `warning` exists only for a non-fatal crate-version mismatch; `error` covers operational failures. Bounded labels keep the exit summary aggregatable.                                                   |
| Ref-name validity (`git check-ref-format`) is part of the `local_tag` check                           | The rendered tag comes from configuration; its validity is the first thing the local-tag lookup must establish, and it keeps `release_version` a pure manifest read.                                    |

## Plan of work

### Task 1 — configuration, CLI flag, resolver

`lading/config_publish_preflight.py`:

- add
  `PROVENANCE_TOML_KEYS = frozenset({"require_tag", "tag_pattern", "remote"})`
  and `"provenance"` to `PUBLISH_TOML_KEYS`;
- add frozen `ProvenanceConfig` with an immutable default instance
  (`require_tag=False`, `tag_pattern="v{version}"`, `remote="origin"`) and a
  `from_mapping` classmethod that validates unknown keys, types, the single
  `{version}` placeholder, and the remote name;
- add `provenance` to `PublishConfig`.

`lading/cli_options.py`: add `REQUIRE_TAG_PARAMETER` (naming
`publish.provenance.require_tag` in the help) and the tri-state
`require_tag: bool | None` field on `PublishFlags`, plus the `RequireTagFlag`
type alias.

`lading/cli.py::_publish_options`: forward `require_tag` unchanged.

`lading/commands/publish.py::PublishOptions`: add `require_tag: bool | None`.

`lading/commands/publish_provenance.py`: `ProvenanceSource` (`configuration`,
`command-line`), `ProvenanceDecision` with an `applies_to(live=...)` query, and
`resolve_provenance(override, *, configured)`.

### Task 2 — version, tag, Git port, policy

`lading/commands/publish_provenance_manifest.py`:
`CargoManifestVersionSource.declared_version` reads the root manifest with
tomlkit and returns `[workspace.package].version`, falling back to
`[package].version`. `lading/commands/publish_provenance_version.py` owns
`validate_release_version` and `render_release_tag`. The validator uses a
**separate strict SemVer pattern**, not the CLI's shared `VERSION_PATTERN`:
that pattern is deliberately wider so `bump` accepts the versions it manages,
while a release identity must be exact (no leading zeroes, no empty
identifiers, ASCII digits only).

`lading/commands/publish_provenance_port.py` holds the
`ReleaseProvenanceRepository` protocol and its `GitOperationalError`;
`publish_provenance_repository.py` holds the `CargoReleaseProvenanceRepository`
adapter. Methods, phrased in the policy's vocabulary rather than Git's:
`is_valid_tag_ref`, `has_local_tag`, `head_commit`, `tag_commit`,
`is_configured_remote`, `remote_tag_oid`; `rev-parse` syntax and `refs/tags/`
prefixes stay inside the adapter. The remote probe is the only call that gets
the prompt guard, the `-c http.lowSpeedLimit`/`http.lowSpeedTime` stall bound,
and a whole-invocation deadline. `GIT_SSH_COMMAND` handling distinguishes two
cases: an operator-supplied value is preserved, while an unconfigured
repository gets `ssh -o BatchMode=yes` so the probe cannot prompt.
`core.sshCommand` is read first, and a configured value also suppresses the
default. `echo_stdout=False` everywhere, and the probe also suppresses stderr
mirroring so a credential-bearing diagnostic is sanitized before it is shown.
`GitOperationalError` carries sanitized, bounded detail. Repository-location
variables are stripped from every invocation's environment.

`lading/commands/publish_plan_order.py`: `resolve_configured_order` and
`resolve_topological_order` moved from `publish_plan.py`.

`lading/commands/publish_plan.py`: `select_publishable_crates`, a side-effect
free query over `_categorize_crates`.

`lading/commands/publish_provenance.py`: `verify_release_provenance` running
`release_version`, `local_tag` and `remote_tag` before the pre-flight,
`confirm_verified_head` after it, and `verify_crate_versions` once the graph is
available. Each started check records one metric, INFO reports each verified
fact, and a crate-version mismatch is a WARNING on an advisory check.

### Task 3 — wiring

`lading/commands/publish.py::run` resolves the decision after the configuration
and runner are known, logs the dry-run "not applicable" line, and otherwise
verifies the tag-side checks before `_run_preflight_checks` without reading a
workspace graph: `cargo metadata` can rewrite a stale `Cargo.lock`, so loading
early would weaken the lockfile freshness guard. After the pre-flight it
discovers the graph once (chaining `FileNotFoundError` as `WorkspaceModelError`
exactly as `_ensure_workspace` already does) — ignoring a caller-supplied
graph, which predates the pre-flight — runs the advisory crate-version check on
it, plans from it, and only then re-checks that `HEAD` still names the verified
commit, immediately before staging.

### Task 4 — documentation and tests

- `docs/users-guide.md`: workflow section, `[publish.provenance]` reference,
  complete example, CLI flag reference, metric labels, limits.
- `docs/lading-design.md`: the provenance stage, its position before preflight,
  and its repository port.
- `docs/developers-guide.md`: metric table row and the port boundary.
- Unit tests: configuration parsing and validation; resolver; version reading;
  the Git adapter with a recording runner (exact argv, `echo_stdout=False`,
  env); the policy (local/remote/non-commit/annotated/peeled/exact filtering,
  mismatch warnings, sanitization, metric labels and counts, exception paths);
  orchestration order; CLI flag plumbing.
- Real-Git integration tests: lightweight, annotated and nested annotated tags,
  unpushed tag, moved tag, bare file remote named `origin`.
- BDD: a missing remote tag in an enabled live publish.

## Acceptance

- A live publish with the check enabled fails before pre-flight when the tag is
  missing, points elsewhere, or is not on the remote; the log names the tag,
  commit and remote verified on success and on failure.
- A dry run with the check enabled publishes as before and logs that the check
  was not run.
- `make check-fmt`, `make lint`, `make typecheck`, `make test`,
  `make markdownlint`, and `make nixie` pass.

## Outcomes & Retrospective

### Milestone 2 — CodeRabbit remediation

The first `coderabbit review --agent` pass over the committed change returned
eight findings. A second pass returned eleven more, including two ordering
defects that changed the design: the tag-side checks now read no workspace
graph, and the graph is discovered after the pre-flight. Both rounds are
recorded below.

1. The users' guide listed crate-version equality among the proved conditions;
   it is advisory (a warning), and the guide now says so.
2. The SSH probe had no deadline beyond connection setup. The command runner
   gained `CaptureControls.timeout`, a whole-invocation deadline that
   terminates, escalates to a kill, reaps the child, and raises
   `CommandTimeoutError`; the remote probe uses it.
3. `HEAD` could move during operator-configured pre-flight auxiliary builds, so
   the staged tree could be another commit. `verify_release_provenance` now
   returns the verified commit and `confirm_verified_head` re-checks it after
   the pre-flight, recording a `head_stable` check.
4. The runner mirrored stderr unconditionally, so a diagnostic carrying URL
   credentials could reach the log before sanitizing. The runner gained
   `CaptureControls.echo_stderr`, and the remote probe suppresses the mirror
   while still capturing the text. The two controls were later bundled into one
   `controls` parameter so the shared port stayed at five arguments, which the
   Pylint ceiling allows and which avoids touching every runner double twice.
5. The exported test helpers carried one-line docstrings; they now document
   inputs, defaults, side effects, and the replacement `run_provenance_check`
   performs.
6. `git ls-remote` also accepts a filesystem path, so a path-shaped
   `publish.provenance.remote` could be probed. The port gained
   `is_configured_remote`, and the probe refuses an unconfigured name.
7. `resolve_commit` treated every non-zero exit as a resolution miss. It now
   uses `--quiet`, maps exit 1 to a miss, and routes anything else through the
   operational path.
8. The same probe deadline as finding 2.

The verification discovered that `tests/unit/publish/conftest.py` replaces
`publish_pipeline._invoke` with a stub returning `(0, "", "")` for every test
in the package; the new guard had therefore passed vacuously. The orchestration
tests now install an explicit evidence double and assert the guard's position
and refusal.

The second review round added:

1. Loading the graph before the pre-flight could rewrite a stale tracked
   `Cargo.lock` before the freshness guard inspected it, and auxiliary builds
   could edit manifests, leaving the plan and the staged tree from different
   states. The tag-side checks now need no graph; the graph is discovered after
   the pre-flight, and the advisory crate check uses that same graph.
2. `recorded_check` counted an interrupted check, such as a
    `KeyboardInterrupt`, as `passed`. The outcome now starts as `error` and
    becomes `passed` only when the body returns normally.
3. `confirm_verified_head` let `GitOperationalError` escape the pre-flight
    error boundary; it now converts it like the main verification.
4. The runner could return success while a relay thread was still draining,
    and a blocked stdin write could outrun the deadline. The deadline now
    starts before the stdin write, relay cleanup always runs, and an incomplete
    bounded drain is reported as a timeout rather than as truncated success.
5. An inherited `GIT_DIR` or `GIT_WORK_TREE` could point the probe at another
    repository; repository-location variables are stripped from the probe
    environment, with a two-repository integration test.
6. The module-wide docstring-exception exclusions were replaced with inline
    suppressions at the affected docstrings.

A third review round added:

1. A doctest example still passed the removed `workspace` argument.
2. The cmd-mox runner's docstring claimed `timeout` was ignored; it applies to
   a locally executed passthrough subprocess, which can raise
   `CommandTimeoutError`.
3. A drain failure was reported as a deadline expiry even when the child had
   exited on its own, and per-thread joins could total twice the documented
   bound. `CommandDrainError` now carries the exit status, and one shared join
   deadline covers every relay thread.
4. `publish_provenance_repository.py` and `subprocess_runner.py` exceeded the
   400-line ceiling. The port and its error type moved to
   `publish_provenance_port.py`, and the deadline machinery and environment
   helpers to `lading/runtime/deadline.py` and `lading/runtime/process_env.py`.
5. The probe set `GIT_SSH_COMMAND`, which overrides an operator's
   `core.sshCommand` or `GIT_SSH` and could replace the identity a private
   remote needs. It no longer sets it; the prompt guard and the deadline bound
   a prompting transport instead.
6. The integration fixture's restricted `PATH` now includes the directory of
   the Git executable it discovered.

A fourth review round added:

1. The ExecPlan still listed the advisory crate-version check among the
   blocking conditions, described an early graph load, and asked for an SSH
   batch-mode default that was later removed. The living document now matches
   the implementation.
2. The developer guide still claimed the cmd-mox runner ignores `timeout`; it
   applies it to passthrough subprocesses.
3. The users' guide's exact-tree advice overstated `--forbid-dirty`: it checks
   the working tree before the pre-flight, so an auxiliary build that modifies
   files afterwards is outside its guarantee. The guide now says so.
4. URL redaction stopped at the first `@` of the authority, so a password
   containing an unencoded `@` leaked its remainder. The pattern is greedy to
   the last `@` before the path, with a regression assertion.
5. Eight refusal paths logged and then raised, so the CLI boundary printed each
   message twice. The checks now raise only, and the boundary reports once.
6. A stdin write could still block after the immediate child exited when a
   descendant held the read end. The write now runs on a daemon thread; the
   deadline terminates the child and the caller reports the failure without
   waiting for the writer.
7. The adapter passes a copy of `os.environ` to the runner, and the DEBUG
   environment record redacted only by key name, so an inherited credential in
   a differently named variable could be logged. The record now contains only
   entries that differ from the inherited environment, with a `DATABASE_URL`
   regression test.
8. `make_provenance_workspace` replaced an explicit empty crate tuple with the
   `alpha` default; only `None` selects the default now.
9. The relay drain used a fixed five-second allowance, which could exceed a
   short deadline. It now spends only the time left in the deadline, shared
   across every thread.

A fifth review round added:

1. The purpose section mixed a pre-flight guarantee with a post-pre-flight one;
   they are now stated separately.
2. A risk bullet still claimed SSH batch mode bounds the probe. The probe no
   longer sets an SSH command; the deadline and prompt guard bound it.
3. A stdin writer still blocked after its share of the deadline was not part of
   the invocation outcome. It now counts as an incomplete drain, so the caller
   reports the failure instead of a clean result.
4. The remaining budget was computed once and reused for both the writer join
   and the relay drain, so the two could spend twice the remaining time. Each
   step now recomputes what is left.

A sixth review round added:

1. A caller-supplied workspace graph predates the pre-flight, so a
   provenance-enabled publish always discovers a fresh one; the HEAD guard now
   runs after planning, immediately before staging, which is the last point at
   which a moved `HEAD` can be refused. The documents state both boundaries.
2. The DEBUG environment record could still contain an *overridden* credential
   such as a `DATABASE_URL` password. It now records override names only, never
   values, and the inherited-value filter is unchanged.
3. Remote names may contain `+`; the validator accepts it while still rejecting
   URLs, paths, and option-like names.
4. URL redaction is anchored on the literal `://` so a long diagnostic line is
   scanned linearly, still stripping through the last `@` of the authority.
5. A crate-version warning is committed only after its summary log returns, so
   an interruption during that log stays `error`.
6. Ref records are split on `\n` rather than `str.splitlines`, which also splits
   on U+2028, a character Git accepts in a ref name. Regression tests cover
   both lookups.
7. The remote probe enables OpenSSH batch mode only when neither
   `GIT_SSH_COMMAND`, `GIT_SSH`, nor the repository's `core.sshCommand` is set,
   so host-key prompts are suppressed without replacing an operator identity.
8. The adapter module exceeded 400 lines again; the probe transport moved to
   `publish_provenance_remote.py` and the environment policies to
   `publish_provenance_environment.py`.
9. Public checks, port methods, command errors, and the deadline helpers gained
   the structured docstrings and failure contracts pydoclint expects.
10. Test helpers write `publish = false` into their manifests, and the
    path-shaped-remote integration test puts the mirror where the relative name
    actually resolves.

A seventh review round added:

1. The users' guide's final success line still showed a remote commit the
   message no longer appends.
2. Forcing a fresh discovery bypassed an injected command runner, because
   `load_workspace` reads the ambient runner. The forced discovery now installs
   the injected runner for its `cargo metadata` call.
3. A `GIT_ASKPASS` inherited from the environment could still display a
   password prompt, because Git consults it before `GIT_TERMINAL_PROMPT`. The
   probe overrides it with an empty value, failing the prompt closed.
4. A timed-out invocation now starts in its own process group on POSIX and the
   signal reaches that group, so a descendant that inherited the child's pipes
   is terminated too. Untimed invocations keep the default group.
5. `make_provenance_workspace` now really does keep an explicit empty crate
   sequence empty; only `None` selects the `alpha` default.
6. The SSH-configuration test isolates itself from a `GIT_SSH_COMMAND` in the
   process environment.

An eighth review round added:

1. A failed `git config --get core.sshCommand` read was treated as "not
   configured", which could silently switch the probe to a default SSH command.
   Only exit 1 (absent) means that now; any other failure is operational.
2. An interrupted wait left a timed, isolated child running, because the new
   session never received the caller's terminal SIGINT. An interrupted wait now
   terminates and reaps the child and its group first.
3. A descendant that ignored SIGTERM survived when the immediate child exited
   within the grace period. The group now receives SIGKILL after the grace even
   in that case, with the child observed through `waitid(WNOWAIT)` so its group
   ID stays reserved until the signal has been sent.
4. The descendant regression test quotes its marker path for the shell.

A ninth review round added:

1. The remote probe captured stderr without a byte limit. `CaptureControls`
   gained `max_capture_chars`; the probe caps at 64 KiB and the relay still
   drains the pipe so a chatty helper cannot block or exhaust memory.
2. The "timed and POSIX" process-group rule appeared three times; one
   `_isolates_process_group` predicate now decides it everywhere.
3. The deadline timer and the waiting thread could both reap the child. The
   waiting thread is now the single owner: it waits with the deadline, then
   terminates and reaps. Stdin delivery stays on a daemon thread, so a blocked
   write cannot delay that wait.
4. `tests/bdd/steps/test_publish_infrastructure.py` was already over the
   400-line ceiling before this change (542 lines at the comparison base). Its
   provenance stubs now live in `test_publish_provenance_stubs.py`, so this
   change adds almost nothing to it; a full split of that pre-existing module
   is left as separate work rather than folded into this feature.

A tenth review round added:

1. The capture cap could cut a credential-bearing URL before its terminating
   `@`, so redaction left a `https://user:secr` prefix. A second pattern strips
   the truncated authority, with an assertion.
2. The capture budget trimmed per chunk rather than per remaining characters,
   so a large chunk could exceed the cap; it now trims to the exact remainder,
   and the test asserts the configured limit.
3. `cmd_mox_runner` dropped `max_capture_chars` for passthrough commands and
   never applied it to stubbed responses; both paths honour it now.
4. `terminate_and_reap` reaped an exited group leader through `poll()` before
   signalling the group, which could let descendants survive. It polls the
   group leader through `waitid(WNOWAIT)` and signals the group even when the
   child has exited.
5. A drain failure after the child exited now kills the remaining group
   before reporting `CommandDrainError`.

An eleventh review round added:

1. A username-only authority cut by the capture cap matched neither redaction
   pattern. The truncated-authority pattern now covers any unterminated
   authority, at the cost of also hiding a bare host in a truncated URL.
2. `CaptureControls` validates its fields at construction: a non-positive
   deadline or a negative capture cap is rejected.
3. The stdin writer closes its pipe even when the write fails, so buffered
   bytes are not flushed again at finalization.
4. `cmd_mox_runner` forwards `echo_stdout` to a passthrough subprocess.

A twelfth review round added:

1. `max_capture_chars` truncated a stubbed response before it was mirrored;
   mirroring now sees the full text and only the returned value is capped.
2. An interrupt during the drain phase skipped group cleanup; the drain is now
   protected by cancellation cleanup.
3. A NaN deadline passes a positivity check but never expires; controls now
   require a finite positive timeout.
4. Descendants were killed as soon as the leader exited, without their share of
   the grace period; the remaining grace is now spent before SIGKILL.
5. The capture-cap test accepted a mirror that stopped at the cap; it now
   asserts every character was mirrored.
6. The descendant regression tests now record the descendant's PID and assert
   that process is gone, instead of inferring termination from a missing file.
7. A capture cut at an unlucky offset could make truncated `ls-remote` output
   look like an exact tag. The probe now fails closed when the capture limit
   was reached.

A thirteenth review round, from CodeScene rather than CodeRabbit, addressed
method size and duplication:

1. `_observe_exit` mixed the non-POSIX wait with a POSIX polling loop. The
   poll is now `_wait_for_group_exit`, so each helper tells one story.
2. `CaptureControls.__post_init__` repeated an "is this a usable control?"
   shape twice. `_control_error` answers that question in one place, returns
   the first offending message, and the initializer raises it. Skylos does not
   follow the dataclass-generated initializer into the helper, so
   `pyproject.toml` records a precise entrypoint rule naming that caller.
3. `check_local_tag` inlined six validation steps. Each now has a named
   predicate or query (`_require_tag_name`, `_require_local_tag`,
   `_resolve_tagged_commit`, `_resolve_head_commit`, `_require_tag_at_head`),
   so the check reads as the sequence of facts it proves.
4. `publish.py` grew past the 400-line ceiling, so `PublishOptions` and its
   docstring moved to `publish_options.py` and are re-exported. The
   option-combination validation stays in `publish.py`: it logs through the
   command's own logger, and a test asserts that banner.
5. Two near-identical deadline tests collapsed into one parametrized case.

The rebase also left `publish.py` with a duplicated `_ensure_workspace` /
`_discover_workspace` block and a duplicated `return`; both are removed, and the
`PublishPreflightError` re-export that tests import from the module is
restored.

A fourteenth round cleared the remaining hosted review findings:

1. `relay_stream` took five arguments and mixed decoding with sink
   bookkeeping. It now takes the stream and a `_Relay` built by the new
   `make_relay` factory, and the thread setup moved into `_start_relay` with a
   `_RelayPlan` value object.
2. `CommandTimeoutError` now reports `termination_seconds` beside the
   configured deadline, and `_granted_grace` scales the `SIGTERM`-to-`SIGKILL`
   window to the deadline. A 0.2 s deadline no longer takes a fresh two seconds
   to report; the message says how long cleanup took.
3. `_kill_remaining_group` no longer treats `PermissionError` as success. A
   reused group belongs to someone else, so it is logged and left alone instead
   of being killed.
4. `provenance_doubles.py` (405 lines) and
   `test_publish_provenance_repository .py` (437 lines) breached the 400-line
   ceiling. The doubles split into `provenance_doubles` and
   `provenance_workspace_doubles`; the adapter tests split into local-evidence,
   remote-probe, and environment/failure modules over a shared
   `provenance_adapter_support`.
5. Two descendant-termination tests collapsed into one parametrized case.
6. Two "reject a bad deadline" tests, duplicated in content, merged into one
   parametrized case while the NaN case kept its own reasoning.

A fifteenth round cleared the remaining CodeRabbit findings:

1. Provenance borrowed `publish_pipeline._invoke`, which maps timeouts and
   drain failures onto `PublishPreflightError` before the adapter can turn them
   into `GitOperationalError`. The adapter now binds the caller's injected
   runner, or the subprocess runner when none was injected, so its own error
   boundary holds on the default live path. A parametrized test asserts both.
2. The release version now uses a strict SemVer grammar of its own. The CLI's
   shared pattern stays deliberately wider so `bump` accepts the versions it is
   asked to manage, but a release identity must be exact: `01.2.3`, `1.2.3-01`,
   and `1.2.3-alpha..1` are refused, and `1.2.3-rc.1+build.7` still passes.
3. The liveness probe treated a zombie descendant as alive. It now reads the
   process state from `/proc` and treats `Z` as terminated.
4. The SSH-preservation assertion inspected the `core.sshCommand` lookup rather
   than the `ls-remote` call it claims to prove; it now selects that call.
5. The graph-reuse test asserted a discovery count, not reuse. The doubles now
   record the graph planning and the crate check receive, and the test asserts
   both are the instance discovery returned.
6. `_kill_remaining_group` has no userspace way to prove ownership after the
   leader is reaped. Rather than promise something unverifiable, its docstring
   now says exactly what is guaranteed, why the escalation is kept, and which
   two failures are handled.

A sixteenth round cleared the two CodeScene findings raised by its re-analysis
of the fourteenth and fifteenth rounds' commits:

1. `_prepare_publication` had reached six positional parameters. Its inputs are
   now one `_PreparationInputs` value object, so `run` builds the run's
   configuration once and the stage reads it by name.
2. `_control_error` held one conditional with two branches. Each field's
   question moved to `_is_usable_timeout` and `_is_usable_capture_cap`, and the
   validator asks them in declaration order. Skylos cannot follow the
   dataclass-generated initializer into that chain, so the two predicates join
   `_control_error` in one entrypoint rule with a reason naming the caller.

## Rebase onto #430 (per-crate outcome reporting)

Main's #430 restructured the publish coordinator around `PublishLedger`,
`_PlanRequest`, a reporting `finally` block, and a `summary_json` option. A
per-commit replay of this branch would have had to re-derive that structure 17
times, and weave's first attempt merged the *first* commit's older provenance
API into the new file rather than the final one. The branch therefore landed as
a single squashed integration commit, `c3973a8a`, whose content is the branch
tip's work expressed against main's structure.

Resolution decisions:

1. `PublishOptions` stays in `publish.py`, where main keeps it, and gains
   `require_tag` beside `summary_json`. The interim `publish_options.py` module
   this branch had introduced was deleted: main never moved the class out, and
   keeping both copies failed the duplication gate.
2. `require_tag` is appended to `PublishFlags` rather than inserted before
   `sccache_stats`. The compatibility test pins the legacy positional order,
   and main had appended `summary_json` for the same reason.
3. Provenance slots into `_prepare_publication`, which main now owns: the tag
   checks run before the pre-flight and read no graph, the graph is discovered
   after it only when provenance ran, the advisory crate-version check runs on
   that fresh graph, and the HEAD guard runs immediately before staging.
4. The two-line absence guards in `_verify_crate_versions` and
   `_confirm_verified_head` share a shape with unrelated guards elsewhere; a
   file-level duplication exception records why extraction would couple
   independent publish stages.

## Rebase onto #428 (forbid dirty live publishes)

Issue #428 moved the working-tree guard out of the pre-flight and into the
publish coordinator (`publish_worktree` plus
`publish._verify_working_tree_policy`). The replay needed three kinds of
reconciliation:

1. `_prepare_publication` now runs **two** pre-staging guards. The dirty-tree
   re-check and the moved-HEAD check both run after planning and immediately
   before staging, because each protects against a different change that the
   pre-flight itself can cause.
2. `CaptureControls` is this branch's shape for the runner port, while #428's
   new modules (`publish_worktree_index`, `worktree_guard_helpers`, and three
   new test modules) still passed `echo_stdout=` directly. Those call sites now
   build a `CaptureControls`, so the port has one calling convention.
3. Two guard tests this branch had added at the pre-flight level became
   unreachable when the guard moved. `test_worktree_guard.py` already covers
   the dirty and missing-repository cases, so the duplicates were removed. The
   guarantee they encoded — that skipping the pre-flight must not silence the
   guard — was re-expressed at the `publish.run` level, where the guard now
   lives.

## Seventeenth round: residual findings CodeRabbit would not close

Seven threads came back with a substantive "still not resolved", and each was
right about something:

1. `provenance_adapter_support.py` defined `_adapter` twice; the duplicate is
   gone.
2. `_SEMVER_PATTERN` used `\d`, which Python matches against Unicode decimal
   digits, so `1٢.2.3` passed. The pattern now spells `[0-9]`, and the
   rejection table covers both a non-ASCII core and a non-ASCII pre-release.
3. `termination_seconds` started after `_wait_with_deadline` returned, which is
   after `terminate_and_reap` had already run, so it never measured the
   termination grace. `_wait_with_deadline` now times its own termination and
   returns a `_WaitOutcome`; the drain adds its own time. A real timed-out
   child, not a stub, drives the new test.
4. `_kill_remaining_group` could signal a recycled group ID after
   `process.wait()` had reaped the leader. A timed POSIX invocation is now
   observed with `WNOWAIT` and left unreaped; the drain runs, the group signal
   (if needed) addresses a provably reserved ID, and only then is the child
   reaped. `deadline.await_group_exit` is that observation, shared with
   `_observe_exit` rather than written twice.
5. The buffered cmd-mox capture-cap fix had no regression test on its own path.
   One now asserts that `max_capture_chars=0` empties the return value while
   the operator still sees the echoed payload.
6. The graph-reuse assertions compared with `==` and never exercised the
   supplied-graph path. They now assert identity, and the supplied-graph test
   proves planning uses the discovered instance and not the supplied one.
7. `_pid_is_alive` treated a missing `/proc` as "dead", which would let the
   descendant tests pass vacuously on a platform without it. It falls back to
   the signal probe there.

## Eighteenth round: what "resolved" required

1. The Unicode SemVer cases had not actually landed: the earlier edit's anchor
   did not match, so the table still listed only ASCII cases. They are in place
   now, and the probe confirms both are refused.
2. `_kill_remaining_group` still had three post-reap paths. It now takes a
   `reserved` flag and sends no signal unless the leader is provably unreaped;
   `await_group_exit` reports "could not observe" separately, because
   `ChildProcessError` means another reaper already released the ID; and the
   interrupt path reaps before re-raising.
3. The deadline contract is documented where callers read it.
   `CaptureControls .timeout` and the developers' guide now say the deadline
   bounds execution, that termination follows it, how the grace is scaled, that
   polling and reaping add a small amount on top, and that
   `CommandTimeoutError.termination_seconds` reports the measured cleanup.
4. The cmd-mox echo tests now cover stderr and a disabled flag at a zero cap,
   and were verified to fail against the pre-fix ordering before being restored.
5. The descendant liveness assertions are skipped, with a reason, where
   `/proc` is unavailable, rather than falling back to a probe that cannot tell
   a zombie from a live process.

## Nineteenth round: CodeScene on the eighteenth

CodeScene measured two methods over its complexity threshold and the module
over its line limit, all from the correctness work in the previous round.

1. `_wait_with_deadline` is now three paths with one owner each:
   `_await_timed_group` (POSIX, observe unreaped), `_terminate_then_report`
   (cleanup and its cost), and a direct `process.wait` for everything else.
2. `_drain_stdin_and_wait` split into `_drain_once` (join within the remaining
   budget) and `_clean_up_after_drain` (signal only while reserved, then reap),
   with `_DrainState` and `_DrainRequest` carrying their inputs.
3. `subprocess_runner.py` had reached 823 lines. The wait/terminate/drain
   machinery moved to `subprocess_wait.py`, and `SubprocessContext` to
   `subprocess_types.py` so the new module can import it without a cycle. The
   runner keeps spawning, relay construction, and stream helpers.

The two modules now share a stdlib import preamble; a reasoned duplication
exception records why extracting it would couple a primitive module to an
orchestrator for no behavioural gain.

## Twentieth round: CodeRabbit's Domain Architecture pre-merge check

The check failed on three points, and all three were right about the code.

1. **The policy read and parsed a manifest.** `read_release_version(Path)`
   called `read_text` and `tomlkit.parse` from the domain path. The new
   `ReleaseVersionSource` port supplies the declared version, and
   `publish_provenance_manifest.CargoManifestVersionSource` is the adapter, so
   the only `read_text`/`tomlkit` use in this feature sits in an adapter. The
   policy keeps `validate_release_version`, because deciding whether text is a
   release identity is domain policy, not I/O.
2. **The port mirrored Git.** `resolve_commit("HEAD")` and
   `refs/tags/<tag>` were domain-side Git vocabulary. The port now names
   `head_commit()`, `tag_commit(tag)` and `has_local_tag(tag)`, and the
   `rev-parse` revision syntax and `refs/tags/` prefixes live only in the
   adapter's private `_peeled_commit`.
3. **The HEAD guard was documented as enforcement.** It is a precondition
   check on `HEAD` immediately before staging, and staging copies the working
   tree. The docstrings, the design document and the users' guide now say
   exactly that, and the users' guide also reflects #428's second dirty-tree
   inspection rather than claiming one check before the pre-flight.

The minor point — CLI flag names inside the `ProvenanceSource` descriptions —
follows the repository's existing `publish_skip.py` precedent, so it is left
as-is and cited in the reply.

## Twenty-first round: the resumed review

CodeRabbit's resumed review raised seven findings; five were real defects in
code or tests, and two were stale statements in this plan.

1. `await_group_exit` could report a timeout for a child that met its budget:
   the final sleep could overshoot the deadline, and the loop then returned
   `False` without looking again. Sleeps are now capped to the remaining
   budget, and one final non-blocking probe runs before reporting a timeout.
2. A timer-driven POSIX wait escaped the interruption handler, because the
   `return _await_timed_group(...)` sat before the `try`. A `KeyboardInterrupt`
   there left the group running and the drain waiting out the deadline. The
   whole wait now sits inside the handler, so an interrupt at any point
   terminates and reaps.
3. `test_run_preflight`'s "git status must not run" stub matched an exact argv
   the guard never issues, so the test passed vacuously. It now matches the
   program and subcommand.
4. The developers' guide still told readers to pass `echo_stdout` directly;
   `CaptureControls` carries both echo settings.
5. This plan's own boundary description placed the HEAD guard straight after
   the pre-flight, and its task text described the shared CLI version pattern
   and an unconditional `GIT_SSH_COMMAND` policy. All three are corrected above.

## Rebase onto #420 (expected archive digests)

Main's #420 added `publish --expect-digests`, and with it a second rewrite of
the publish coordinator, a redacting command runner, and a shared stream relay.
All twelve commits were replayed, with Git's built-in text merge instead of the
semantic merge driver; the first commit carried nearly all of the
reconciliation.

1. The provenance stage now sits in main's coordinator. `_prepare_publication`
   runs the tag-side checks after the live credential gate and before
   `_preflight_and_refresh_plan`, which takes the evidence, runs the advisory
   crate-version check on the graph discovered after the pre-flight, and
   confirms `HEAD` after the dirty-tree re-check. `_PlanRequest`, `_PlannedRun`,
   `_ensure_workspace` and `_discover_workspace` no longer exist;
   `_refreshed_workspace` chooses the post-pre-flight graph instead.
2. Main keeps `PublishOptions` in `publish_options.py`, so `require_tag` lives
   there, and `cli_publish_options.publish_options` forwards the flag. This
   reverses decision 1 of the #430 rebase, which followed main's layout at the
   time.
3. A live run without a supplied graph discovers the workspace for the
   credential gate, as it did when the gate loaded it privately. The run-level
   provenance tests therefore expect a `load-workspace` event before
   `credentials`, and assert that exactly one discovery follows the pre-flight.
4. Only a provenance run binds an injected runner to the post-pre-flight
   discovery. Main states that a run without digests keeps its ambient
   discovery runner, and a run without provenance still does.
5. The runner port keeps this branch's `controls=CaptureControls(...)` shape.
   Main's new callers and doubles (`redacting_runner`, the sccache statistics
   queries, `publish_execution._map_errors`, and seven test modules) passed
   `echo_stdout=` and were migrated. `redacting_runner` now forwards every
   control, so a checked run honours deadlines and the capture cap too.
6. One relay implementation remains: main's `stream_relay.relay_decoded`. It
   gained the capture cap as `RelayCapture.max_chars`, and this branch's
   `_Relay`, `make_relay`, `relay_stream` and their plan object were removed in
   its favour, so mirrored output is redacted and captured output is capped by
   the same loop.
7. Environment overrides are logged by name only (`process_env`). Main's
   `env_redaction` module masked values by key name and known secret, which
   names-only logging makes unnecessary; the module and its two value-masking
   tests were removed, and the token-in-another-variable test now asserts the
   property against `process_env`.
8. `SubprocessContext` carries main's `secrets` beside this branch's deadline
   and capture fields, and `run_logged` remains the single place the command
   line is logged.
9. Two dirty-tree tests in `test_run_preflight.py` duplicated the canonical
   ones in `test_run_dirty_policy.py` and patched `publish_pipeline._invoke`,
   which main removed; the duplicates were dropped, and the guard-survives-skip
   test injects its runner through `PublishOptions.command_runner`.
10. Design §7.6.1 named the port's old signature. It now states the
    `controls` signature; ADR-015 itself is unchanged.
11. The duplication gate reported six families once main's code was in the
    scan. Five are the import-preamble and two-line-guard exceptions this
    branch already recorded, restated against the merged modules; the
    `publish.py` guard exception no longer names `subprocess_runner.py`,
    whose relay guard left with the branch's relay. The sixth was real:
    `deadline.await_group_exit` repeated its non-blocking `waitid` probe
    for the final look, so `_probe_unreaped_exit` now holds it once.
