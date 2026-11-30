Feature: Lading end-to-end workflows in a temporary Git repository

  Scenario: Bumping versions in a non-trivial workspace marks the repo dirty
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    And all workspace manifests are at version "1.0.0"
    And internal dependency versions are updated to "1.0.0"
    And the workspace README contains version "1.0.0"
    And the Git working tree has uncommitted changes

  Scenario: Publishing crates in dry-run mode validates the full workflow
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    And the workspace README was adopted for all crates
    When I commit the E2E workspace changes
    When I run lading publish --forbid-dirty in the E2E workspace
    Then the command succeeds
    And cargo preflight was run for the workspace
    And the publish order is "core, utils, app"
    And cargo package was invoked for each crate
    And cargo publish --dry-run was invoked for each crate
    And cargo publish omits --allow-dirty when forbid-dirty is set

  Scenario: Tutorial workflow bumps and publishes in dry-run mode
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    And all workspace manifests are at version "1.0.0"
    And internal dependency versions are updated to "1.0.0"
    And the workspace README contains version "1.0.0"
    And the workspace README was adopted for all crates
    When I run lading publish in the E2E workspace
    Then the command succeeds
    And cargo preflight was run for the workspace
    And the publish order is "core, utils, app"
    And cargo publish uses --allow-dirty in the default publish flow

  Scenario: Live publish refuses a dirty working tree
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    When I stage a rename and an untracked file with spaces in the E2E workspace
    When I run lading publish --live in the E2E workspace
    Then the command fails
    And the publish error lists the modified manifest "crates/app/Cargo.toml"
    And the publish error lists the rename "README.md -> README live.md"
    And the publish error lists the untracked path "notes and plans.txt"
    And no cargo command was invoked

  Scenario: Live publish refuses non-UTF-8 dirty paths without lossy reporting
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I create a non-UTF-8 tracked rename in the E2E workspace
    When I run lading publish --live in the E2E workspace
    Then the command fails
    And the publish error reports paths that are not valid UTF-8
    And no cargo command was invoked

  Scenario: Live publish detects a change hidden by an index flag
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I mark a modified tracked file assume-unchanged in the E2E workspace
    When I run lading publish --live in the E2E workspace
    Then the command fails
    And the publish error lists a path hidden by Git index flags
    And no cargo command was invoked

  Scenario: Live publish refuses an unverifiable index-flagged path
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I hide a modified non-UTF-8 tracked file behind an index flag in the E2E workspace
    When I run lading publish --live in the E2E workspace
    Then the command fails
    And the publish error reports an unverifiable index-flagged path
    And no cargo command was invoked

  Scenario: Live publish allows a dirty working tree with --no-forbid-dirty
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And cargo commands are stubbed for publish operations
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    When I run lading publish --live --no-forbid-dirty in the E2E workspace
    Then the command succeeds
    And the stderr warns that dirty live publication is allowed
    And cargo publish uses --allow-dirty in live mode

  Scenario: Bump rebuilds Cargo.lock files for nested manifests
    Given a non-trivial workspace in a Git repository at version "0.1.0"
    And the workspace rebuilds a nested standalone lockfile during bump
    When I run lading bump "1.0.0" in the E2E workspace
    Then the command succeeds
    And all workspace manifests are at version "1.0.0"
    And the CLI output lists the regenerated lockfiles
    And the workspace Cargo.lock files are updated