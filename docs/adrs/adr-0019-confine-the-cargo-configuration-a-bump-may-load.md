# Architectural decision record (ADR) 0019: Confine the Cargo configuration a bump may load

## Status

Accepted. `lading bump` refuses untrusted Cargo configuration by default and
runs every bump-owned Cargo invocation in one isolated session; a reviewed
workspace-root configuration is loaded only with explicit, non-self-granted
consent.

## Date

2026-12-15.

## Context and problem statement

`lading bump` runs `cargo metadata` and `cargo update` from the workspace root.
Cargo merges configuration from every source it can see, highest precedence
first: environment variables, the nearest `.cargo/config.toml` walking up from
the working directory through every ancestor, the same files under
`$CARGO_HOME`, and `/etc/cargo/config.toml` on Unix. Within a directory the
legacy `.cargo/config` wins over `.cargo/config.toml`, and every top-level
`include` key loads further files ranked below the including file. Any of those
sources can replace a registry under `[source]` or set `credential-provider` and
`cargo:token-from-stdout`, which run an arbitrary command with the invoking
user's privileges.

ADR-012 confined every bump *write target* and validated the whole plan before
mutation, but that guarantee governs paths Lading writes, not processes Cargo
runs. A maintainer who runs the release helper in an untrusted checkout can
have a planted `.cargo/config.toml` execute commands as themselves during the
lockfile step. The write-target confinement gives no protection against that,
and the helper cannot fix it without changing what the lockfile resolves.
Downstream, `ortho-config` carries the same requirement (its ADR-0031 records
the consuming-side trust boundary).

## Decision drivers

- No bump-owned Cargo process may start before the configuration source graph
  is validated.
- The default must protect callers who already run `lading bump` without opting
  into anything.
- A maintainer must be able to keep legitimate, reviewed source replacement and
  build settings working.
- The checkout must not be able to authorize itself.
- The existing write plan, read-only discovery, and lockfile mapping must be
  preserved.

## Decision outcome

### Confinement by default, consent for workspace configuration

A new `--trust-workspace-cargo-config` flag and a keyword-only
`BumpOptions.trust_workspace_cargo_config` default to `False`, and neither can
be set from `lading.toml` or an environment variable. Without consent, any
selected workspace-root configuration file refuses the run, and any ancestor or
system source is refused outright. With consent, only the canonical workspace
root's own `.cargo` configuration and its validated in-workspace includes are
approved; ancestor and system sources stay refused. The ambient Cargo home is
excluded, not refused: the source selector omits that layer and the session
runs Cargo with a private home, so nothing under the operator's home is loaded,
copied, or rejected for its contents.

### Files stay in place; the child environment is replaced

Approved files are read where they are, and Cargo runs at the canonical
workspace root. Copying or rewriting configuration into an isolated home would
have to reproduce Cargo's config-relative path rules and every executable
setting. Instead the session owns a private `CARGO_HOME` and temporary
directory outside the checkout and builds a replacement environment:
allowlisted platform variables, the C locale, an absolute `PATH` filtered of
entries that resolve inside the workspace, and none of the inherited Cargo,
Rust wrapper, registry-token, or Git configuration variables, while a local
`CARGO_NET_OFFLINE` is preserved. The session wraps the caller's
`CommandRunner` so only Cargo invocations receive that environment.

### Shared source selection, explicit trust, and drift rechecks

`bump_cargo_config_sources` selects and traverses the configuration graph with
`tomlkit`, honouring the legacy-filename precedence and Cargo's include order,
and is shared with the lockfile override check. `bump_cargo_trust` makes the
decision, records a content digest per approved file and each genuinely absent
optional include, logs provenance without contents, and re-reads everything
before every Cargo launch. A planned write that would touch an approved file or
create a recorded absent optional include is rejected before commit.
`/etc/cargo/config.toml` is a conservative Unix policy check probed through an
injectable seam. `cli.bump` stops preloading the workspace so
`commands.bump.run` discovers it inside the trust decision through the session.

## Options considered

- **Copy or rewrite configuration into the isolated home.** It would have to
  reproduce every config-relative base and every executable setting. Rejected.
- **Strip selected executable settings from otherwise untrusted files.** It
  requires enumerating every setting that can run a program, and a missed one
  reopens the hole. Rejected.
- **Report sources without enforcing a trust decision.** It leaves the default
  unsafe. Rejected in favour of a fail-closed default with explicit consent.

## Consequences

- A caller who follows an existing release command gains the protection without
  changing anything.
- A workspace that relies on ambient source replacement or an authenticated
  cache fails closed until it commits reviewed in-workspace settings and passes
  the flag, or runs `--no-rebuild-lockfiles` and refreshes the lockfile in a
  trusted environment. Neither option clears a refused *ancestor* source on its
  own: if an ancestor directory holds a `.cargo/config.toml`, every mode
  refuses until that source is removed or the bump runs from a checkout whose
  ancestry carries no Cargo configuration. A file only in the ambient Cargo
  home is excluded by the private home rather than refused.
- The boundary is a Cargo-configuration policy, not an OS sandbox: approved
  settings may themselves run programs, a trusted installed toolchain is
  assumed, and a concurrent rewrite between the check and Cargo's read is not
  rolled back.
- `--no-rebuild-lockfiles` still skips lockfile-specific validation, but the
  workspace discovery it performs goes through the same trust check.

## References

- Issue #438, confine the Cargo configuration a release may load.[^1]
- ADR-012, confine every bump write target.[^2]
- Cargo configuration reference.[^3]

[^1]: <https://github.com/leynos/lading/issues/438>
[^2]: <adr-0012-confine-bump-write-targets.md>
[^3]: <https://doc.rust-lang.org/cargo/reference/config.html>
