# Architectural decision record (ADR) 0020: Run test fixtures through Cuprum

## Status

Accepted on 2026-12-27. Test fixtures use Cuprum for external commands.

## Date

2026-12-27

## Context and problem statement

Decision D6 in the adoption postmortem retained direct process launches in
tests to keep the observations independent.[^1] This left a second execution
path for setup, assertions and teardown. An environment overlay on that path
could silently restore a credential the test had removed.

## Decision outcome

Reject D6. Use a test-only catalogue and replace the child environment when a
fixture supplies one. Keep production permissions unchanged. Check what the
child actually saw through argument records, stream contents, filesystem
effects and exit status. For live probes, wait for the child's readiness marker
before signalling it and collect the child on every exit path.

## Consequences

The tests still exercise real programs. A failed setup stops the fixture, while
an expected non-zero exit remains available for assertions. If a probe needs an
unsupported operation, reproduce it on the pinned version and track the gap
upstream before proceeding. A direct launch would reintroduce the second
execution path.

[^1]: [Cuprum adoption postmortem](../postmortems/cuprum-v0-2-0-beta3-adoption.md)
