Feature: lading publish sends the adopted README to the registry

  Scenario Outline: The staged manifest names the adopted README
    Given a committed Cargo workspace with a member that adopted the README
    When the workspace is published as a dry run that <checkout> the Git checkout
    Then cargo metadata in the staged copy reports readme "README.md" for "adopter"
    And cargo metadata in the staged copy reports readme "OWN.md" for "own"
    And cargo package no longer warns about the adopted README
    And Cargo is <told> to accept a dirty staged copy
    And the working tree is unchanged

    Examples:
      | checkout | told     |
      | omits    | not told |
      | keeps    | told     |
