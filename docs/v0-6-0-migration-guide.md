# Migration guide: v0.5.0 to v0.6.0

## Who should read this

Maintainers who run `lading bump` in a workspace that carries a Cargo
configuration file (`.cargo/config.toml` or `.cargo/config`) should read this
guide. Lading 0.6.0 confines the Cargo configuration a bump may load: by
default the release helper refuses to run `cargo metadata` and `cargo update`
under Cargo configuration it cannot vouch for. A workspace with no Cargo
configuration in the checkout, no ancestor or system configuration, and no
reliance on an ambient cache or registry needs no change. A workspace with a
root `.cargo/config.toml` must follow
[section 1](#1-workspace-cargo-configuration-now-needs-explicit-consent), even
when that file is committed to the checkout. A workspace that relies on ambient
Cargo settings, including an ambient cache used with `CARGO_NET_OFFLINE` set,
must follow [section 3](#3-workspaces-that-relied-on-ambient-cargo-settings):
the private `CARGO_HOME` cannot use that cache.

## Impact at a glance

| Priority           | Area                      | What to do                                                      |
| ------------------ | ------------------------- | --------------------------------------------------------------- |
| Required if called | Workspace `.cargo` config | Review it and pass `--trust-workspace-cargo-config` to load it. |
| Required           | Ancestor Cargo config     | Remove it, or run from a checkout with clear ancestry.          |
| Required           | `/etc/cargo/config.toml`  | Remove it; moving the checkout does not help on the same host.  |
| Required if called | Ambient registry or cache | Commit reviewed source settings, or refresh separately.         |

_Table 1: Obligations when moving from v0.5.0 to v0.6.0. "Required if called"
means the action applies only when the described configuration is present, and
is required for a workspace that has it: an offline workspace that relied on
its ambient cache must change its workflow before a bump will resolve._

## 1. Workspace Cargo configuration now needs explicit consent

Before 0.6.0, `lading bump` ran Cargo under whatever configuration the checkout
and environment supplied. Any `.cargo/config.toml` in the workspace, its
ancestors, the ambient `$CARGO_HOME`, or a file those name through `include`
could replace a registry under `[source]` or install a `credential-provider`,
which runs a command as the invoking user. A planted file in an untrusted
checkout could therefore execute commands during a release.

From 0.6.0, a bump validates the configuration sources before the first Cargo
launch and refuses by default. To load a reviewed workspace `.cargo` config,
and the files it includes inside the workspace, add the consent flag:

Before:

```bash
lading bump 1.2.3
```

After:

```bash
lading bump 1.2.3 --trust-workspace-cargo-config
```

The flag trusts only the canonical workspace root's own configuration and its
in-workspace includes. It cannot be set from `lading.toml` or an environment
variable, because the checkout must not authorize itself.

## 2. Ancestor, Cargo-home and system configuration

An ancestor directory above the workspace that holds Cargo configuration (for
example `~/projects/.cargo/config.toml` above `~/projects/myrepo`) is refused
whatever the consent flag says. Remove that source, or run the bump from a
checkout whose ancestry carries no Cargo configuration.

`/etc/cargo/config.toml` on Unix is likewise refused regardless of consent, but
moving the checkout cannot avoid it on the same host: remove the system file,
or run where no system Cargo configuration exists.

The ambient Cargo home is different: a file only there is not refused. The bump
runs Cargo with a private `CARGO_HOME` and a private temporary directory
outside the checkout, so the original home's files are neither loaded nor
copied. It also filters the child `PATH` of checkout entries and drops
inherited Cargo, Rust-wrapper, registry-token, and Git configuration variables.

## 3. Workspaces that relied on ambient Cargo settings

A workspace that relied on an ambient registry, an authenticated cache, or an
inherited `credential-provider` to resolve a lockfile fails closed until it
either supplies the dependencies the private home cannot reach and runs with
`--trust-workspace-cargo-config`, or runs with `--no-rebuild-lockfiles` and
refreshes the lockfile separately in a trusted environment.
`--no-rebuild-lockfiles` skips lockfile-specific validation, but the workspace
discovery it performs still goes through the same trust check.

Committing source settings alone is not enough for a workspace whose crates
exist only in the ambient cache. The private `CARGO_HOME` never reads that
cache, so provide the dependencies in the checkout where Cargo can find them:
vendor them with `cargo vendor` and commit both the vendored directory and the
`.cargo/config.toml` `[source]` replacement that points at it, then pass
`--trust-workspace-cargo-config`.

A private registry needs the same care with credentials. The bump strips every
`CARGO_`-prefixed variable, including `CARGO_REGISTRY_TOKEN`, and its private
`CARGO_HOME` holds no `credentials.toml`, so Cargo's built-in `cargo:token`
provider finds nothing to read. A reviewed `credential-provider` in the
workspace configuration must therefore obtain its credential from a source the
confined environment still has: a command it runs, a file it reads from a path
the configuration names, or an allowed proxy or TLS setting. A provider that
reads the ambient Cargo home or an inherited `CARGO_` token variable will not
work, whatever the consent flag says; use the separate-refresh route for such a
registry.

The boundary is a Cargo-configuration policy, not an OS sandbox: approved
settings may themselves run programs, a trusted installed toolchain is assumed,
and a concurrent process that rewrites a file between the check and Cargo's
read is not rolled back.

## Checklist

- [ ] Review the workspace `.cargo/config.toml` and its in-workspace includes.
- [ ] Pass `--trust-workspace-cargo-config` for an approved workspace config.
- [ ] Remove any ancestor Cargo configuration, or run from a checkout whose
      ancestry carries none.
- [ ] Remove any `/etc/cargo/config.toml`; moving the checkout does not avoid
      a system file on the same host.
- [ ] If the workspace relied on an ambient registry or cache, supply the
      dependencies (vendored, with their `[source]` config) and a credential
      provider the confined environment can satisfy, or refresh the lockfile
      separately.

## Symptoms and remedies

- `Preflight error: bump refused the Cargo configuration ...` — review the
  named file, then rerun with `--trust-workspace-cargo-config`.
- A `Preflight error` naming an ancestor Cargo configuration — remove the
  named ancestor file, or move the workspace.
- A `Preflight error` saying a system Cargo configuration is present — remove
  the system file, or run where none exists.
- A bump that previously regenerated the lockfile now fails to resolve a
  registry crate — commit reviewed source settings and pass the flag, or run
  with `--no-rebuild-lockfiles` and refresh the lockfile separately.
