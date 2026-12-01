"""Decide when the registry adapter should retry an archive lookup.

Classify transient transport and HTTP failures and apply the attempt
limit and remaining deadline. The caller owns sleeping, subsequent
attempts and reporting.
"""

import http
import http.client
import urllib.error

from lading.commands.publish_registry_reads import BudgetExhaustedError

ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
_RETRYABLE_STATUSES = frozenset({
    http.HTTPStatus.TOO_MANY_REQUESTS,
    http.HTTPStatus.INTERNAL_SERVER_ERROR,
    http.HTTPStatus.BAD_GATEWAY,
    http.HTTPStatus.SERVICE_UNAVAILABLE,
    http.HTTPStatus.GATEWAY_TIMEOUT,
})


def retry_delay(
    error: BaseException, *, attempt: int, remaining: float
) -> float | None:
    """Return the wait for one more attempt, or ``None`` when retrying must stop.

    Returns
    -------
    float | None
        The delay when a transient failure leaves enough attempts and time.
    """
    if attempt >= ATTEMPTS or remaining <= RETRY_DELAY_SECONDS:
        return None
    match error:
        case BudgetExhaustedError():
            result = False
        case urllib.error.HTTPError():
            result = error.code in _RETRYABLE_STATUSES
        case OSError() | http.client.IncompleteRead():
            result = True
        case _:
            result = False
    return RETRY_DELAY_SECONDS if result else None
