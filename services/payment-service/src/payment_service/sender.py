"""Sends payment results to the Integration Engine, and tries again when that fails."""

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx2
from syncbridge_common.context import CORRELATION_ID_HEADER, correlation_id_var
from syncbridge_common.webhooks import SIGNATURE_HEADER, sign

from payment_service.models import Webhook
from payment_service.repository import PaymentDatabase
from payment_service.service import DUPLICATE_WEBHOOK

BATCH_SIZE = 20

logger = logging.getLogger(__name__)


class WebhookSender:
    def __init__(
        self,
        database: PaymentDatabase,
        http: httpx2.AsyncClient,
        url: str,
        secret: str,
        timeout_seconds: float,
        retry_delays_seconds: Sequence[float],
    ) -> None:
        self.database = database
        self.http = http
        self.url = url
        self.secret = secret
        self.timeout_seconds = timeout_seconds
        self.retry_delays_seconds = retry_delays_seconds

    async def send_due(self) -> None:
        """No transaction is open while sending, so a slow receiver holds no locks."""
        now = datetime.now(UTC)
        # Long enough for two requests, so a webhook still being sent is not taken again.
        claimed_until = now + timedelta(seconds=2 * self.timeout_seconds + 5)
        async with self.database.transaction() as repository:
            webhooks = await repository.claim_webhooks(now, claimed_until, BATCH_SIZE)
        await asyncio.gather(*(self._deliver(webhook) for webhook in webhooks))

    async def _deliver(self, webhook: Webhook) -> None:
        correlation_id_var.set(webhook.payload["correlation_id"])  # Only for this task.
        code = await self._post(webhook)
        accepted = code is not None and 200 <= code < 300
        if accepted and webhook.payment_token == DUPLICATE_WEBHOOK:
            await self._post(webhook)

        now = datetime.now(UTC)
        status, next_attempt_at = "delivered", None
        if not accepted:
            status = "exhausted"
            if webhook.attempts <= len(self.retry_delays_seconds):
                delay = self.retry_delays_seconds[webhook.attempts - 1]
                status, next_attempt_at = "pending", now + timedelta(seconds=delay)
        async with self.database.transaction() as repository:
            await repository.record_attempt(
                webhook.event_id, status, code, next_attempt_at, now if accepted else None
            )
        logger.log(
            logging.INFO if accepted else logging.WARNING,
            "Webhook delivered" if accepted else "Webhook not accepted",
            extra={
                "event_id": webhook.event_id,
                "event_type": webhook.event_type,
                "payment_id": webhook.payment_id,
                "attempt": webhook.attempts,
                "response_code": code,
                "delivery_status": status,
            },
        )

    async def _post(self, webhook: Webhook) -> int | None:
        """Return the response code, or None if there was no response."""
        body = json.dumps(webhook.payload).encode()
        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign(self.secret, body),
            CORRELATION_ID_HEADER: webhook.payload["correlation_id"],
        }
        try:
            async with asyncio.timeout(self.timeout_seconds):
                response = await self.http.post(self.url, content=body, headers=headers)
        except httpx2.HTTPError, TimeoutError:
            return None
        return response.status_code
