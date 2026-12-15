# Confine the Cargo configuration a bump release may load

Status: IN PROGRESS

Issue: <https://github.com/leynos/lading/issues/438>

Lody session:
<https://lody.ai/leynos/sessions/f3256980-0d43-4040-b66a-8e85045de319>

## Purpose

`lading bump` runs `cargo metadata` and `cargo update` from the workspace root.
Cargo merges configuration from every source it can see, and any of those
sources can replace a registry under `[source]` or set `credential-process`,
which runs an arbitrary command as the invoking user. The write-target
confinement preflight added for issue #409 proves which paths a plan may write,
but it does not govern Cargo, so a planted `.cargo/config.toml` in an untrusted
checkout can execute commands during a release.

After this change `lading bump` establishes an explicit trust decision before
the first Cargo launch, runs every bump-owned Cargo invocation through one
isolated session, and refuses by default. A maintainer who has reviewed the
workspace configuration opts in with `--trust-workspace-cargo-config`.

## Conformance basis

- Upstream issue `leynos/lading#438`, including the accepted CodeRabbit plan
  attached to it.
- ADR-012 (confine bump write targets) and its amendment for Cargo
  configuration lockfile overrides.
- `AGENTS.md` quality gates, documentation maintenance, and architecture
  boundaries.

## Invariants and failure modes

- No bump-owned Cargo process starts before the configuration source graph has
  been validated.
- Without consent, any selected Cargo configuration file outside the workspace
  root, and any selected workspace-root configuration file, refuses the run.
- With consent, only the canonical workspace root `.cargo` configuration and
  its validated in-workspace includes are approved. Ancestor directories, the
  ambient Cargo home, and `/etc/cargo/config.toml` are refused.
- Every Cargo invocation in one bump uses the same replacement environment: a
  private temporary `CARGO_HOME` outside the checkout, an absolute `PATH`
  filtered of checkout entries, and no inherited Cargo, Rust wrapper, registry
  token, or Git configuration variables.
- The trust graph is rechecked before every Cargo spawn and before commit.
- A planned write that would modify an approved or potential configuration
  input is rejected before it is committed.
- `--no-rebuild-lockfiles` still skips lockfile-specific validation, but its
  discovery still goes through the trust preflight and the isolated session.
- Dry runs stay lock-free and read-only.

## Milestones

- EP-M1 (source graph): shared Cargo configuration selection and include
  traversal (`bump_cargo_config_sources.py`), consumed by both the lockfile
  override check and the trust preflight.
- EP-M2 (trust decision): `bump_cargo_trust.py` approves or refuses the source
  graph, records content digests, emits provenance, and rejects
  write-plan/config collisions.
- EP-M3 (session): `bump_cargo_session.py` owns the private Cargo home and the
  replacement environment, wraps the selected runner, and rechecks drift at
  each Cargo boundary.
- EP-M4 (wiring): `BumpOptions.trust_workspace_cargo_config`, the CLI flag, and
  bump-owned discovery under the session; `cli.bump` stops loading the
  workspace before the trust decision.
- EP-M5 (evidence): unit refusal/consent tests, real-Cargo integration for
  refusal and approved vendored source replacement, and documentation.

## Decisions

- Confinement is the default; workspace trust requires explicit consent
  (`--trust-workspace-cargo-config`), and neither CLI nor library consent can
  be granted through `lading.toml` or an environment variable.
- Approved files stay in place and Cargo runs at the canonical workspace root
  with a replacement environment. Copying or rewriting configuration would have
  to reproduce Cargo's config-relative path rules.
- `/etc/cargo/config.toml` is treated as a conservative Unix policy check: it
  refuses when present or unprovable, probed through an injectable seam.
- The lockfile planner and regenerator receive the same replacement mapping the
  runner executes with; the ambient `CARGO_RESOLVER_LOCKFILE_PATH` refusal is
  retained even though the variable is stripped from children.
- Arbitrary caller-supplied lockfile repositories are trusted programmatic
  code; the built-in Cargo adapter is rebound to the session.

## Acceptance commands

The targeted unit suites:

```bash
uv run --locked pytest \
  tests/unit/test_bump_cargo_config_sources.py \
  tests/unit/test_bump_cargo_trust.py \
  tests/unit/test_bump_cargo_session.py \
  tests/unit/test_bump_lockfile_config.py \
  tests/unit/test_cli_bump_flags.py \
  tests/unit/test_cli_dispatch.py \
  tests/unit/test_bump_preflight_cli.py \
  tests/unit/test_bump_plan_execution_cli.py
```

The real-Cargo integration lanes:

```bash
uv run --locked pytest -rs tests/integration/test_bump_confinement_cargo.py
uv run --locked pytest -rs tests/integration/test_bump_cargo_trust_cargo.py
```

The full repository gates: `make check-fmt`, `make lint`, `make typecheck`,
`make test`, `make markdownlint`, and `make nixie`.

## Progress

- [x] EP-M1 source graph: `lading/commands/bump_cargo_config_sources.py`,
  shared with `bump_lockfile_config.py`.
- [x] EP-M2 trust decision: `lading/commands/bump_cargo_trust.py`.
- [x] EP-M3 session: `lading/commands/bump_cargo_session.py`.
- [x] EP-M4 wiring: `BumpOptions.trust_workspace_cargo_config`, the CLI flag,
  and bump-owned discovery under the session; `cli.bump` no longer preloads the
  workspace.
- [x] EP-M5 evidence and documentation: unit and real-Cargo integration tests,
  the users' guide, the design note, and ADR-019.

## Lessons

- `tempfile.TemporaryDirectory` cleanup lists through an `os.scandir` file
  descriptor on Python 3.15, so a test that monkeypatches `os.scandir` to raise
  for a path must pass descriptor calls through. The session also uses
  `ignore_cleanup_errors=True` so cleanup cannot mask the bump's real outcome.
- The lockfile override check reads `CARGO_RESOLVER_LOCKFILE_PATH` from both the
  supplied environment mapping and the ambient environment: a session-bound
  repository passes its stripped mapping, so the ambient read is what still
  rejects an operator's override.
- The Cargo home ranks *lowest* in Cargo's merge order, not highest. The source
  selection walks from the Cargo home through the ancestors to the workspace
  root, so a caller that keeps the last assignment observes the effective value.
