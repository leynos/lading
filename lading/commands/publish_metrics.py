"""Record publication telemetry with redacted crate labels.

The coordinator supplies a sink to Cargo execution and to downgrade
reporting. Checked runs queue observations until the final set of
credentials is known. Ordinary runs write observations immediately.
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import typing as typ

from lading.utils import metrics

if typ.TYPE_CHECKING:
    from lading.utils.exception_redaction import Redact

# Stable metric identities consumed by the release telemetry summary.
CARGO_DURATION_METRIC = "publish.cargo.duration"
INDEX_LOOKUP_DOWNGRADE_METRIC = "publish.index_lookup_downgrade"

type _PublishObservation = cabc.Callable[[Redact], None]


@dc.dataclass(frozen=True, slots=True)
class PublishMetrics:
    """Record with a live redactor, optionally deferring until all values are known."""

    redact: Redact = str
    pending: list[_PublishObservation] | None = dc.field(default=None, repr=False)

    def _record(self, observation: _PublishObservation) -> None:
        """Flush immediately for ordinary runs and direct adapters."""
        if self.pending is None:
            observation(self.redact)
        else:
            self.pending.append(observation)

    def observe_cargo(self, command: str, crate: str, elapsed: float) -> None:
        """Record one duration with a display-safe crate label."""
        self._record(
            lambda redact: metrics.observe_duration(
                CARGO_DURATION_METRIC, elapsed, subcommand=command, crate=redact(crate)
            )
        )

    def count_index_downgrade(self, command: str, missing_crate: str) -> None:
        """Count a downgrade with a display-safe dependency label."""
        self._record(
            lambda redact: metrics.increment_counter(
                INDEX_LOOKUP_DOWNGRADE_METRIC,
                subcommand=command,
                missing_crate=redact(missing_crate),
            )
        )


@contextlib.contextmanager
def collect_publish_metrics(
    redact: Redact, *, deferred: bool
) -> cabc.Generator[PublishMetrics]:
    """Collect metrics while a checked runner can still learn values to redact.

    Yields
    ------
    PublishMetrics
        The sink for this run. Checked observations enter shared telemetry
        after publication, while the final redactor still knows every value.
    """
    pending: list[_PublishObservation] | None = [] if deferred else None
    try:
        yield PublishMetrics(redact=redact, pending=pending)
    finally:
        if pending is not None:
            for observation in pending:
                observation(redact)
