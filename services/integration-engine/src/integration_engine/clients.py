"""Calls to the other services. Every call can be repeated without extra effect."""

import re
from typing import Any

import httpx2
from pydantic import BaseModel
from syncbridge_common.context import CORRELATION_ID_HEADER, get_correlation_id

from integration_engine.models import (
    InsufficientStock,
    NewPayment,
    OrderDetails,
    ServiceCallFailed,
)

INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"


class PaymentReply(BaseModel):
    id: str


class ItemReply(BaseModel):
    sku: str
    quantity: int


class OrderReply(BaseModel):
    id: str
    items: list[ItemReply]
    total_minor: int
    currency: str
    updated_at: str


def read_code(response: httpx2.Response) -> str:
    """The error code, unless it is something unexpected, which could hold personal data."""
    try:
        code = response.json()["error"]["code"]
    except ValueError, KeyError, TypeError:
        return ""
    return code if isinstance(code, str) and re.fullmatch(r"[A-Z_]{1,64}", code) else ""


class ServiceClients:
    def __init__(
        self, http: httpx2.AsyncClient, order: str, customer: str, payment: str, inventory: str
    ) -> None:
        self.http = http
        self.order_url = f"{order}/api/v1"
        self.customer_url = f"{customer}/api/v1"
        self.payment_url = f"{payment}/api/v1"
        self.inventory_url = f"{inventory}/api/v1"

    async def request_payment(self, payment: NewPayment) -> str:
        """Return the payment's ID."""
        body = {
            "order_id": payment.order_id,
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "payment_token": payment.payment_token,
        }
        return (await self._call(PaymentReply, "POST", f"{self.payment_url}/payments", body)).id

    async def get_order(self, order_id: str) -> OrderDetails:
        reply = await self._call(OrderReply, "GET", f"{self.order_url}/orders/{order_id}")
        return self._to_details(reply)

    async def set_order_status(self, order_id: str, status: str) -> OrderDetails:
        url = f"{self.order_url}/orders/{order_id}/status"
        return self._to_details(await self._call(OrderReply, "PATCH", url, {"status": status}))

    async def deduct_stock(self, order_id: str, items: dict[str, int]) -> None:
        body = {
            "order_id": order_id,
            "items": [{"sku": sku, "quantity": count} for sku, count in items.items()],
        }
        await self._send("POST", f"{self.inventory_url}/stock-deductions", body)

    async def save_order_summary(
        self, customer_id: str, order_id: str, total_minor: int, currency: str, confirmed_at: str
    ) -> None:
        url = f"{self.customer_url}/customers/{customer_id}/orders/{order_id}"
        body = {"total_minor": total_minor, "currency": currency, "confirmed_at": confirmed_at}
        await self._send("PUT", url, body)

    @staticmethod
    def _to_details(order: OrderReply) -> OrderDetails:
        return OrderDetails(
            order_id=order.id,
            items={item.sku: item.quantity for item in order.items},
            total_minor=order.total_minor,
            currency=order.currency,
            updated_at=order.updated_at,
        )

    async def _call[T: BaseModel](
        self, reply: type[T], method: str, url: str, body: dict[str, Any] | None = None
    ) -> T:
        response = await self._send(method, url, body)
        try:
            return reply.model_validate_json(response.content)
        except ValueError:
            raise ServiceCallFailed("The answer could not be read") from None

    async def _send(
        self, method: str, url: str, body: dict[str, Any] | None = None
    ) -> httpx2.Response:
        headers = {CORRELATION_ID_HEADER: get_correlation_id() or ""}
        try:
            response = await self.http.request(method, url, json=body, headers=headers)
        except httpx2.HTTPError as error:
            raise ServiceCallFailed(f"No answer: {type(error).__name__}") from None
        if response.is_success:
            return response
        code = read_code(response)
        if response.status_code == 409 and code == INSUFFICIENT_STOCK:
            raise InsufficientStock("Not enough stock")
        raise ServiceCallFailed(f"Answered {response.status_code} {code}".strip())
