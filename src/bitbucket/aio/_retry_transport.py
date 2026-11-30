from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import httpx

from bitbucket._retry_transport import _exceeds_limit
from bitbucket._retry_transport import _parse_retry_after
from bitbucket.retry import CqsKind
from bitbucket.retry import RetryPolicy
from bitbucket.retry import compute_delay
from bitbucket.retry import should_retry

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable


class AsyncRetryTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        next_transport: httpx.AsyncBaseTransport,
        *,
        policy: RetryPolicy,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.next_transport = next_transport
        self.policy = policy
        self.sleep = sleep

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        kind = request.extensions.get("bitbucket_cqs", CqsKind.NON_IDEMPOTENT_COMMAND)
        # 1-indexed: `attempt` is the count of requests already made, so that
        # `should_retry`'s `attempt >= policy.max_attempts` guard caps the total
        # request count at `max_attempts` (NO_RETRY = max_attempts=1 means exactly
        # one request, not one retry).
        attempt = 1
        while True:
            response = await self.next_transport.handle_async_request(request)
            # Read eagerly: the body must be available to the caller whether or not we retry,
            # and leaving the connection half-consumed before a retry is a bug.
            await response.aread()
            if not should_retry(self.policy, kind, response.status_code, attempt):
                return response
            # compute_delay's exponent is 0-indexed by retry count (first retry -> backoff_base),
            # whereas `attempt` here is the 1-indexed count of requests already made.
            retry_after = _parse_retry_after(response)
            if _exceeds_limit(self.policy, retry_after):
                return response
            delay = compute_delay(self.policy, attempt - 1, retry_after)
            await self.sleep(delay)
            attempt += 1

    async def aclose(self) -> None:
        await self.next_transport.aclose()
