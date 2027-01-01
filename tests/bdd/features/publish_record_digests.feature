Feature: lading publish records the digests a checked publish accepts

  Scenario Outline: Recorded digests satisfy a checked publish
    Given a committed Cargo workspace to record with an adopting and a plain crate
    When the digests are recorded from a stage that <checkout> the Git checkout
    Then only the adopting crate differs from a plain cargo package
    And a checked publish of the same commit verifies "adopter" and "own"

    Examples:
      | checkout |
      | omits    |
      | keeps    |

  Scenario Outline: A one-byte change fails the check
    Given a committed Cargo workspace to record with an adopting and a plain crate
    When the digests are recorded from a stage that omits the Git checkout
    And one byte of "<crate>" is changed and committed
    Then a checked publish fails naming "<crate>"

    Examples:
      | crate   |
      | adopter |
      | own     |

  Scenario: Recording covers a crate whose sibling is not on the registry
    Given a committed Cargo workspace to record with an adopting and a plain crate
    And a member "app" that depends on the unpublished "adopter"
    When the digests are recorded from a stage that omits the Git checkout
    Then the digest file names "adopter", "app" and "own"
    And the digest for "app" is that of the archive Cargo wrote
