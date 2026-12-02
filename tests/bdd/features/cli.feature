Feature: Lading CLI scaffolding
  Scenario: Bumping workspace versions updates Cargo manifests
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading bump 1.2.3 with that workspace
    Then the bump command reports manifest updates for "1.2.3"
    And the CLI output lists manifest paths "- Cargo.toml" and "- crates/alpha/Cargo.toml"
    And the workspace manifest version is "1.2.3"
    And the crate "alpha" manifest version is "1.2.3"

  Scenario: Dry running the bump command previews manifest updates
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading bump 1.2.3 with that workspace using --dry-run
    Then the bump command reports a dry-run plan for "1.2.3"
    And the CLI output lists manifest paths "- Cargo.toml" and "- crates/alpha/Cargo.toml"
    And the workspace manifest version is "0.1.0"
    And the crate "alpha" manifest version is "0.1.0"

  Scenario: Bump refreshes tracked Cargo.lock files
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has tracked Cargo.lock files
    When I invoke lading bump 1.2.3 with that workspace
    Then the CLI output lists lockfile path "- Cargo.lock (lockfile)"
    And the bump command refreshed tracked lockfiles

  Scenario: Bump rebuilds configured nested lockfiles
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has tracked Cargo.lock files
    And a nested lockfile manifest is configured at "nested/Cargo.toml"
    When I invoke lading bump 1.2.3 with that workspace
    Then the CLI output lists lockfile path "- Cargo.lock (lockfile)"
    And the CLI output lists lockfile path "- nested/Cargo.lock (lockfile)"
    And the bump command refreshed tracked lockfiles

  Scenario: Bump refreshes a discovered nested Cargo.lock file
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has a tracked nested Cargo.lock file
    When I invoke lading bump 1.2.3 with that workspace
    Then the CLI output lists lockfile path "- Cargo.lock (lockfile)"
    And the CLI output lists lockfile path "- fixtures/minimal/Cargo.lock (lockfile)"
    And the bump command refreshed workspace and nested tracked lockfiles

  Scenario: Bump dry-run does not modify lockfiles
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has tracked Cargo.lock files
    When I invoke lading bump 1.2.3 with that workspace using --dry-run
    Then the CLI output lists lockfile path "- Cargo.lock (lockfile)"
    And the bump command did not refresh tracked lockfiles

  Scenario: Bumping with an invalid version fails fast
    Given a workspace directory with configuration
    When I invoke lading bump 1.2 with that workspace
    Then the bump command reports an invalid version error for "1.2"

  Scenario: Bumping workspace versions skips excluded crates
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with crates alpha and beta
    And bump.exclude contains "alpha"
    When I invoke lading bump 1.2.3 with that workspace
    Then the crate "alpha" manifest version is "0.1.0"
    And the crate "beta" manifest version is "1.2.3"

  Scenario: Bumping updates internal dependency requirements
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with internal dependency requirements
    When I invoke lading bump 1.2.3 with that workspace
    Then the dependency "beta:alpha@dependencies" has requirement "^1.2.3"
    And the dependency "beta:alpha@dev-dependencies" has requirement "~1.2.3"
    And the dependency "beta:alpha@build-dependencies" has requirement "1.2.3"

  Scenario: Bumping updates documentation TOML fences
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains a TOML dependency snippet for "alpha"
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace
    Then the documentation file "README.md" contains "alpha = \"1.2.3\""
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Bumping rewrites Cargo install commands in console fences
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains a console Cargo command for "alpha"
    And bump.documentation.globs contains "README.md"
    And bump.documentation.command_languages contains "console"
    When I invoke lading bump 1.2.3 with that workspace
    Then the documentation file "README.md" contains "cargo add alpha@1.2.3"
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Bumping updates workspace and target documentation fences
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains workspace and target dependency snippets for "alpha"
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace
    Then the workspace and target documentation fences record version "1.2.3"
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Dry running a bump leaves workspace and target fences unchanged
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains workspace and target dependency snippets for "alpha"
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace using --dry-run
    Then the workspace and target documentation file is unchanged
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Bumping restricts documentation version rewriting to bumped crates
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains a mixed TOML documentation sample
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace
    Then the documentation file "README.md" contains "[dependencies]"
    And the documentation file "README.md" contains "alpha = \"1.2.3\""
    And the documentation file "README.md" retains the fence "metadata"
    And the documentation file "README.md" retains the fence "unrelated-application"
    And the documentation file "README.md" retains the fence "inherited-version"
    And the documentation file "README.md" does not contain "version = \"1.2.3\""
    And the CLI output lists documentation path "- README.md (documentation)" once

  Scenario: Bumping resolves documented dependency aliases by package
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README documents a renamed dependency and a colliding key
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace
    Then the documentation file "README.md" contains "config_layer = { package = \"alpha\", version = \"1.2.3\" }"
    And the documentation file "README.md" contains "alpha = { package = \"unrelated\", version = \"3.0.0\" }"
    And the documentation file "README.md" does not contain "alpha = { package = \"unrelated\", version = \"1.2.3\" }"

  Scenario: Dry running the bump command shows the documentation diff
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains a TOML dependency snippet for "alpha"
    And bump.documentation.globs contains "README.md"
    When I invoke lading bump 1.2.3 with that workspace using --dry-run and --diff
    Then the bump command reports a dry-run plan for "1.2.3"
    And the bump output contains a documentation diff for "README.md"
    And the documentation file "README.md" contains "alpha = \"0.1.0\""

  Scenario: Bumping excludes an immediate migration guide from documentation
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And bump.documentation.globs contains "README.md"
    And bump.documentation.globs contains "docs/**/*.md"
    And bump.documentation.exclude contains "docs/*-migration-guide.md"
    And the workspace file "README.md" contains:
      """
      # Usage

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    And the workspace file "docs/guide.md" contains:
      """
      # Guide

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    And the workspace file "docs/v0-1-0-migration-guide.md" contains:
      """
      # Before

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    When I invoke lading bump 1.2.3 with that workspace
    Then the workspace file "README.md" contains exactly:
      """
      # Usage

      ```toml
      [dependencies]
      alpha = "1.2.3"
      ```
      """
    And the workspace file "docs/guide.md" contains exactly:
      """
      # Guide

      ```toml
      [dependencies]
      alpha = "1.2.3"
      ```
      """
    And the workspace file "docs/v0-1-0-migration-guide.md" contains exactly:
      """
      # Before

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    And the CLI output lists documentation path "- README.md (documentation)"
    And the CLI output lists documentation path "- docs/guide.md (documentation)"
    And the stdout does not contain "docs/v0-1-0-migration-guide.md"

  Scenario: Bumping preserves a documentation fence marked no-bump
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And bump.documentation.globs contains "README.md"
    And the workspace file "README.md" contains:
      """
      # Migration

      <!-- lading: no-bump -->
      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    When I invoke lading bump 1.2.3 with that workspace
    Then the workspace file "README.md" contains exactly:
      """
      # Migration

      <!-- lading: no-bump -->
      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```

      ```toml
      [dependencies]
      alpha = "1.2.3"
      ```
      """
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Dry running a bump preserves a documentation fence marked no-bump
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And bump.documentation.globs contains "README.md"
    And the workspace file "README.md" contains:
      """
      # Migration

      <!-- lading: no-bump -->
      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    When I invoke lading bump 1.2.3 with that workspace using --dry-run
    Then the workspace file "README.md" contains exactly:
      """
      # Migration

      <!-- lading: no-bump -->
      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```

      ```toml
      [dependencies]
      alpha = "0.1.0"
      ```
      """
    And the CLI output lists documentation path "- README.md (documentation)"

  Scenario: Bumping transposes workspace README to crates
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading bump 1.2.3 with that workspace
    Then the crate "alpha" README contains "# Workspace README"
    And the CLI output lists README path "- crates/alpha/README.md (readme)"

  Scenario: Bumping rewrites relative links in transposed README
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README contains a relative link to "docs/v0-6-0-migration-guide.md"
    When I invoke lading bump 1.2.3 with that workspace
    Then the crate "alpha" README contains "../../docs/v0-6-0-migration-guide.md"

  Scenario: Bumping errors when workspace README is missing for opted-in crates
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace README is removed
    When I invoke lading bump 1.2.3 with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Workspace README.md is required by crates that set readme.workspace = true"

  Scenario: Bumping workspace versions when already up to date
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace manifests record version "1.2.3"
    And the crate "alpha" README already matches the workspace README
    When I invoke lading bump 1.2.3 with that workspace
    Then the bump command reports no manifest changes for "1.2.3"

  Scenario: Running the publish command with a workspace root
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading publish with that workspace
    Then the publish command prints the publish plan for "alpha"

  Scenario: Publish command reports skipped crates and missing exclusions
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with publish filtering cases
    And publish.exclude contains "gamma"
    And publish.exclude contains "missing-delta"
    When I invoke lading publish with that workspace
    Then the publish command prints the publish plan for "alpha"
    And the publish command reports manifest-skipped crate "beta"
    And the publish command reports configuration-skipped crate "gamma"
    And the publish command reports missing exclusion "missing-delta"

  Scenario: Publish command lists multiple configuration skipped crates
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with publish filtering cases
    And publish.exclude contains "gamma"
    And publish.exclude contains "delta"
    When I invoke lading publish with that workspace
    Then the publish command prints the publish plan for "alpha"
    And the publish command reports configuration-skipped crates "gamma, delta"
    And the publish command omits section "Configured exclusions not found in workspace:"

  Scenario: Publish command reports no publishable crates
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with no publishable crates
    When I invoke lading publish with that workspace
    Then the publish command reports that no crates are publishable
    And the publish command reports manifest-skipped crate "alpha"
    And the publish command reports manifest-skipped crate "beta"

  Scenario: Publish command orders crates by dependency
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    When I invoke lading publish with that workspace
    Then the publish command lists crates in order "alpha, beta, gamma"

  Scenario: Publish command packages crates in publish order
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    When I invoke lading publish with that workspace
    Then the publish command packages crates in order "alpha, beta, gamma"

  Scenario: Publish command executes cargo publish in dry-run mode
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    When I invoke lading publish with that workspace
    Then the publish command performs cargo publish dry-run for crates "alpha, beta, gamma"

  Scenario: Publish command supports live publishing
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    When I invoke lading publish with that workspace using --live
    Then the publish command performs live cargo publish for crates "alpha, beta, gamma"
    And the publish command interleaves live package and publish for crates "alpha, beta, gamma"

  Scenario: Publish command continues past already published crate versions
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    And cargo publish reports crate "alpha" already uploaded
    When I invoke lading publish with that workspace
    Then the publish command performs cargo publish dry-run for crates "alpha, beta, gamma"

  Scenario: Publish command honours configured order
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    And publish.order is "gamma, beta, alpha"
    When I invoke lading publish with that workspace
    Then the publish command lists crates in order "gamma, beta, alpha"

  Scenario: Publish command ignores dev dependency cycles
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a dev dependency cycle
    When I invoke lading publish with that workspace
    Then the publish command lists crates in order "alpha, beta"

  Scenario: Publish command rejects duplicate publish order entries
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency chain
    And publish.order is "alpha, alpha"
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Duplicate publish.order entries: alpha"

  Scenario: Publish command reports dependency cycles
    Given a workspace directory with configuration
    And cargo metadata describes a workspace with a publish dependency cycle
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Cannot determine publish order due to dependency cycle involving: alpha, beta"

  Scenario: Publish command aborts when cargo check fails
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And cargo check fails during publish pre-flight
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Pre-flight cargo check failed with exit code 1: cargo check failed"

  Scenario: Publish command aborts when cargo test fails
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And cargo test fails during publish pre-flight
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Pre-flight cargo test failed with exit code 1: cargo test failed"

  Scenario: Publish pre-flight aborts when lockfile is stale
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And publish pre-flight finds a stale tracked Cargo.lock
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Tracked Cargo.lock files are stale after manifest version changes."

  Scenario: Publish keeps the lockfile probe's metadata document out of stdout
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And publish pre-flight probes a fresh tracked Cargo.lock with a large metadata document
    When I invoke lading publish with that workspace
    Then the CLI exits with code 0
    And the stdout does not contain "LADING-METADATA-SENTINEL"

  Scenario: Publish pre-flight error includes repair command
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And publish pre-flight finds a stale tracked Cargo.lock
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "cargo generate-lockfile --manifest-path"

  Scenario: Publish pre-flight aggregates every stale Cargo.lock file
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And publish pre-flight finds multiple stale tracked Cargo.lock files
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Tracked Cargo.lock files are stale after manifest version changes."
    And the stderr contains workspace path "Cargo.lock"
    And the stderr contains workspace path "sub/Cargo.lock"
    And the stderr contains "cargo generate-lockfile --manifest-path"
    And the stderr contains workspace path "Cargo.toml"
    And the stderr contains workspace path "sub/Cargo.toml"

  Scenario: Publish pre-flight skips configured cargo test crates
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.test_exclude contains "alpha"
    When I invoke lading publish with that workspace
    Then the publish command excludes crate "alpha" from pre-flight tests

  Scenario: Publish pre-flight ignores blank test excludes
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.test_exclude contains blank entries
    When I invoke lading publish with that workspace
    Then the publish command does not add pre-flight excludes

  Scenario: Publish pre-flight limits cargo test targets to libraries and binaries
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.unit_tests_only is true
    When I invoke lading publish with that workspace
    Then the publish command limits pre-flight tests to libraries and binaries

  Scenario: Auxiliary build commands run before publish pre-flight
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.aux_build contains command "cargo fmt"
    And the preflight command "cargo fmt" exits with code 0 and stderr ""
    When I invoke lading publish with that workspace
    Then the publish command runs auxiliary build "cargo::fmt"

  Scenario: Cargo test pre-flight forwards configured environment variables
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.env sets "DYLINT_LOCALE" to "cy"
    When I invoke lading publish with that workspace
    Then the cargo test pre-flight env contains "DYLINT_LOCALE"="cy"

  Scenario: Cargo test pre-flight injects compiletest extern flags
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.compiletest_extern maps "lint_macro" to "target/liblint_macro.so"
    When I invoke lading publish with that workspace
    Then the cargo test pre-flight env includes "--extern lint_macro" in RUSTFLAGS

  Scenario: Publish surfaces compiletest stderr artefacts
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.stderr_tail_lines is 1
    And cargo test fails with compiletest artefact "ui.stderr"
    When I invoke lading publish with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Compiletest stderr artefacts"
    And the stderr contains "ui.stderr"
    And the stderr contains "line2"

  Scenario: Configured skip suppresses the pre-flight build checks
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.skip is true
    When I invoke lading publish with that workspace
    Then the publish command runs no pre-flight build commands
    And the stderr contains "the lading.toml [preflight] skip setting"

  Scenario: A skipped pre-flight still verifies the tree and the lockfiles
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And publish pre-flight probes a fresh tracked Cargo.lock with a large metadata document
    And preflight.skip is true
    When I invoke lading publish with that workspace using --forbid-dirty
    Then the publish command still verified the working tree and tracked lockfiles

  Scenario: The --skip-preflight flag suppresses the pre-flight build checks
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I run "lading publish --skip-preflight"
    Then the publish command runs no pre-flight build commands
    And the stderr contains "the --skip-preflight command-line flag"

  Scenario: LADING_SKIP_PREFLIGHT suppresses the pre-flight build checks
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the environment variable LADING_SKIP_PREFLIGHT is set to "1"
    When I invoke lading publish with that workspace
    Then the publish command runs no pre-flight build commands
    And the stderr contains "the LADING_SKIP_PREFLIGHT environment variable"

  Scenario: --no-skip-preflight reinstates a configured skip
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And preflight.skip is true
    When I run "lading publish --no-skip-preflight"
    Then the publish command runs the pre-flight cargo check and cargo test

  Scenario: The pre-flight build checks run by default
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading publish with that workspace
    Then the publish command runs the pre-flight cargo check and cargo test

  Scenario: Publish command rejects dirty workspaces with --forbid-dirty
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has uncommitted changes
    When I invoke lading publish with that workspace using --forbid-dirty
    Then the CLI exits with code 1
    And the stderr contains "Workspace has uncommitted changes; commit or stash them before publishing, or use --no-forbid-dirty (PublishOptions(allow_dirty=True)) when the dirty state is deliberate."
    And the stderr contains "Cargo.toml"

  Scenario: Live publish rejects a dirty workspace by default
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has uncommitted changes
    When I invoke lading publish with that workspace using --live
    Then the CLI exits with code 1
    And the stderr contains "Workspace has uncommitted changes"
    And the stderr contains "Cargo.toml"
    And the publish command invoked no cargo package or publish

  Scenario: Live publish allows a dirty workspace with --no-forbid-dirty
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has uncommitted changes
    When I run "lading publish --live --no-forbid-dirty"
    Then the publish command prints the publish plan for "alpha"
    And the stderr contains "Live publish is allowed from a dirty working tree"
    And the publish command passes --allow-dirty to live cargo publish

  Scenario: Publish command allows dirty workspaces by default
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace has uncommitted changes
    When I invoke lading publish with that workspace
    Then the publish command prints the publish plan for "alpha"

  Scenario: Publish command removes its staged workspace copy
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    When I invoke lading publish with that workspace
    Then the publish command prints the publish plan for "alpha"
    And the staged workspace copy has been removed

  Scenario: Staging omits configured paths from the retained copy
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace contains staging markers
    And publish.stage_exclude is ".git, venv"
    When I invoke lading publish with that workspace, retaining the staged copy
    Then the publish command prints the publish plan for "alpha"
    And the retained staging tree omits paths ".git, venv"
    And the retained staging tree retains paths "target/fixture/Cargo.toml"

  Scenario: Staging omits .git by default
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace contains staging markers
    When I invoke lading publish with that workspace, retaining the staged copy
    Then the publish command prints the publish plan for "alpha"
    And the retained staging tree omits paths ".git"
    And the retained staging tree retains paths "venv/marker, target/fixture/Cargo.toml"

  Scenario: Publish command strips all patch entries when configured
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace manifest patches crates "alpha, serde"
    And publish.strip_patches is "all"
    When I invoke lading publish with that workspace, retaining the staged copy
    Then the publish command prints the publish plan for "alpha"
    And the publish staging manifest has no patch section

  Scenario: Publish command strips patch entries per crate
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace manifest patches crates "alpha, serde"
    And publish.strip_patches is "per-crate"
    When I invoke lading publish with that workspace, retaining the staged copy
    Then the publish command prints the publish plan for "alpha"
    And the publish staging manifest omits patch entries "alpha"
    And the publish staging manifest retains patch entries "serde"

  Scenario: Publish command preserves patch entries when stripping is disabled
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And the workspace manifest patches crates "alpha, serde"
    And publish.strip_patches is false
    When I invoke lading publish with that workspace, retaining the staged copy
    Then the publish command prints the publish plan for "alpha"
    And the publish staging manifest retains patch entries "alpha, serde"

  Scenario: Running the bump command without configuration
    Given a workspace directory without configuration
    And cargo metadata describes a sample workspace
    When I invoke lading bump 1.2.3 with that workspace
    Then the bump command reports manifest updates for "1.2.3"
    And the workspace manifest version is "1.2.3"
    And the crate "alpha" manifest version is "1.2.3"

  Scenario: Bumping rejects an escaping configured lockfile manifest
    Given a workspace directory with configuration
    And cargo metadata describes a sample workspace
    And a nested lockfile manifest is configured at "../outside/Cargo.toml"
    When I invoke lading bump 1.2.3 with that workspace
    Then the CLI exits with code 1
    And the stderr contains "Preflight error"
    And the stderr contains "../outside/Cargo.toml"
    And the workspace manifest version is "0.1.0"
