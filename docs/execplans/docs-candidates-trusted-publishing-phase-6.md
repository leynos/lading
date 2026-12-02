# Document release candidates and trusted publishing

Status: Complete; documentation scope only. Runtime implementation remains
proposed in roadmap phase 6.

## Purpose and scope

Add a proposed release-candidate design and extend the roadmap with phase 6,
following the user-authorized architecture discussion and df12 documentation
skills. The result must explain what Lading, `shared-actions`, and consuming
repositories each own, distinguish existing capabilities from proposed ones,
and provide measurable implementation tasks.

The working baseline is `a6877a59f9d59afe0560cee92437edc29ac08c55`. This branch
implements the documentation plan only. It does not implement phase 6, change
runtime behaviour, publish packages, modify release workflows, or close the
provenance work in issue #379. It also carries one test-only determinism fix,
described below, that changes no product behaviour.

## Constraints and tolerances

- Preserve the scope and completion history of roadmap phases 1–5.
- Leave existing command contracts and accepted ADRs intact.
- Keep the candidate design and ADR-017 explicitly proposed.
- Restrict the documentation changes to the new design, proposed ADR, this
  plan, roadmap, documentation index, and the primary design's navigation link.
  The only non-documentation change is the test-only determinism fix in
  `tests/unit/test_log_redaction_hooks.py` that keeps the gate run independent
  of ambient colour settings.
- Use numbered design sections, numeric footnotes, British Oxford spelling,
  and inline roadmap references compatible with `mapsplice`.
- Record validation limitations rather than weakening repository gates, pins,
  or accepted scope to obtain a passing result. A test-only determinism fix is
  permitted when a gate exposes a genuine environment coupling, provided it
  preserves the test's assertions.

No additional implementation approval is needed for the documentation already
requested. Future runtime and cross-repository work follows the unchecked
roadmap tasks and each repository's normal review process.

## Conformance basis

- Repository [agent instructions](../../AGENTS.md) and
  [documentation style guide](../documentation-style-guide.md).
- The df12 `tech-design-doc`, `roadmap-doc`, `df12-copy`, `pr-creation`, and
  `commit-message` skills, including the research, editing, and roadmap
  conventions from `leynos/df12-documentation-skills`.
- Existing command policy:
  [ADR-016](../adrs/adr-0016-verify-archives-against-expected-digests.md).
- Architectural context: the [primary design](../lading-design.md) and
  [roadmap](../roadmap.md).
- Pinned Lading, Wireframe, and Netsuke source observations plus the official
  Cargo, GitHub, and crates.io references in the
  [candidate design](../release-candidates-design.md#references).

## Milestones and acceptance

1. Establish the source baseline and outline. Acceptance: every proposed
   capability has a clear existing/new distinction and an identified owner;
   current protocol and OIDC claims have primary sources.
2. Write the candidate design, proposed ADR, and phase 6. Acceptance: each
   roadmap task links to a design section, names an observable result, and has
   satisfiable dotted dependencies; all phase 6 checkboxes remain unchecked.
3. Integrate and validate documentation. Acceptance: index links and section
   anchors resolve, the JSON specimen parses, the documentation diff stays
   within the six-file scope with only the declared test-only determinism fix
   outside it, and formatting, Markdown, and diagram gates pass. Record any
   environmental or baseline gate failures explicitly.
4. Prepare the requested draft PR handoff. Acceptance: the complete branch diff,
   reviewer entrypoints, and validation record distinguish this completed
   documentation plan from future phase 6 implementation. The associated PR
   records the publication and review state of the branch.

## Progress

- [x] Inspected the Lading baseline, documentation rules, and current df12
  skills; independently reviewed release protocol and source behaviour.
- [x] Established the design outline and parsed the separate candidate JSON
  specimen before incorporating it.
- [x] Drafted the proposed design, ADR, and phase 6 with 23 unchecked tasks.
- [x] Complete editing and independent protocol, source, and contract reviews;
  check links, dependency order, and the documentation gates.
- [x] Prepare the documentation changes and validation record for the requested
  draft PR handoff.
- [x] Pin the Rich traceback test console as non-terminal after the full gate
  run exposed ambient `FORCE_COLOR` styling; its redaction assertions remain
  unchanged.

## Surprises and discoveries

The existing publisher already has expected-digest and summary JSON support.
The final fresh-upload comparison hashes Cargo's local archive; the summary
writer remains best effort. The published `v0.4.0b1` CLI lacks the current-main
flags. These observations rule out describing either feature as wholly absent
or treating the published beta as an adequate candidate release.

Current crates.io checks the caller workflow identity rather than forbidding
reusable workflows. The consumer-local publisher job therefore expresses a
selected trust boundary. GitHub now supports a bounded `queue: max` concurrency
setting. Both findings correct assumptions in the initial discussion.

Issue #379 already has active provenance work. Phase 6 integrates that work
without duplicating it or imposing lockstep versions on every workspace.

## Decision log

- Keep platform transport and identity in `shared-actions`; keep archive and
  registry policy in portable Lading.
- Record the substantive new boundary in proposed ADR-017 without modifying
  accepted ADR-016.
- Use a job/authority table instead of a new diagram because it expresses the
  complete privilege boundary compactly. Existing diagrams still undergo the
  repository's nixie gate.
- Preserve earlier roadmap bodies and completion states; add the phase 6
  preamble and implementation sequence without marking proposed work complete.

## Verification plan

Run `make fmt`, `make check-fmt`, `make markdownlint`, and `make nixie` with
the repository's tool versions and Python 3.14. Check the candidate specimen,
relative links, section anchors, unique task numbering, dependency order, and
the full branch diff. Repository-wide `make lint` and `make test` also form
part of the requested contributor gates; distinguish environmental failures
from failures introduced by the documentation.

## Outcomes and retrospective

The design, proposed decision, and 23 unchecked phase 6 tasks form one
documentation change. Navigation links expose the proposal without changing
runtime guidance or accepted command behaviour. The review tightened empty-set
rejection, independently bound verification, pre-authentication metadata
validation, and the limits of ambiguous-upload recovery.

The PR description records command results. An earlier executor sandbox blocked
repository-wide lint and tests; a later unrestricted run completed
`make check-fmt`, `make lint`, `make typecheck`, and `make test` successfully.
That first unrestricted test run exposed one baseline test whose assertions
depended on ambient colour settings; it now pins its Rich console as
non-terminal, with its redaction assertions unchanged. These results cover the
documentation change only, not phase 6 implementation.
