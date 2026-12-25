"""Calls to the other services. Every call can be repeated without extra effect."""

import re
from typing import Any

import httpx2
from pydantic import BaseModel
from syncbridge_common.context import CORRELATION_ID_HEADER, get_correlation_id

from integration_engine.models import (
    InsufficientStock,
    NewPayment,
    Notice,
    OrderDetails,
    OrderRefused,
    PaymentState,
    ServiceCallFailed,
    TemporaryFailure,
)

INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"
TOO_MANY_REQUESTS = 429


class ShipmentReply(BaseModel):
    """What the operator sees. The customer's ID is left out."""

    tracking_number: str
    status: str
    created_at: str
    packed_at: str | None = None
    shipped_at: str | None = None
    delivered_at: str | None = None


class ShipmentsReply(BaseModel):
    items: list[ShipmentReply]


class PaymentReply(BaseModel):
    id: str


class PaymentDetails(PaymentReply):
    status: str
    amount_minor: int
    currency: str
    failure_code: str | None


class PaymentsReply(BaseModel):
    items: list[PaymentDetails]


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


class CustomerChoice(BaseModel):
    id: str
    name: str


class ProductChoice(BaseModel):
    sku: str
    name: str
    unit_price_minor: int
    currency: str
    is_active: bool
    on_hand: int


class CustomerList(BaseModel):
    items: list[CustomerChoice]


class ProductList(BaseModel):
    items: list[ProductChoice]


class ServiceClients:
    def __init__(
        self,
        http: httpx2.AsyncClient,
        order: str,
        customer: str,
        payment: str,
        inventory: str,
        notification: str,
        shipping: str,
    ) -> None:
        self.http = http
        self.health_urls = {
            "order-service": f"{order}/health/ready",
            "customer-service": f"{customer}/health/ready",
            "payment-service": f"{payment}/health/ready",
            "inventory-service": f"{inventory}/health/ready",
            "notification-service": f"{notification}/health/ready",
            "shipping-service": f"{shipping}/health/ready",
        }
        self.order_url = f"{order}/api/v1"
        self.customer_url = f"{customer}/api/v1"
        self.payment_url = f"{payment}/api/v1"
        self.inventory_url = f"{inventory}/api/v1"
        self.notification_url = f"{notification}/api/v1"
        self.shipping_url = f"{shipping}/api/v1"

    async def request_payment(self, payment: NewPayment) -> str:
        """Return the payment's ID."""
        body = {
            "order_id": payment.order_id,
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "payment_token": payment.payment_token,
        }
        return (await self._call(PaymentReply, "POST", f"{self.payment_url}/payments", body)).id

    async def find_payment(self, order_id: str) -> PaymentState | None:
        url = f"{self.payment_url}/payments?order_id={order_id}"
        reply = await self._call(PaymentsReply, "GET", url)
        if not reply.items:
            return None
        payment = reply.items[0]  # An order has one payment at most.
        return PaymentState(
            payment_id=payment.id,
            status=payment.status,
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            failure_code=payment.failure_code,
        )

    async def refund_payment(self, payment_id: str) -> None:
        await self._send("POST", f"{self.payment_url}/payments/{payment_id}/refund")

    async def get_order(self, order_id: str) -> OrderDetails:
        reply = await self._call(OrderReply, "GET", f"{self.order_url}/orders/{order_id}")
        return self._to_details(reply)

    async def set_order_status(self, order_id: str, status: str) -> OrderDetails:
        url = f"{self.order_url}/orders/{order_id}/status"
        return self._to_details(await self._call(OrderReply, "PATCH", url, {"status": status}))

    async def cancel_order(self, order_id: str, reason: str) -> None:
        url = f"{self.order_url}/orders/{order_id}/status"
        await self._send("PATCH", url, {"status": "cancelled", "reason": reason})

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

    async def notify_customer(self, notice: Notice) -> None:
        """The Notification Service sends one email per order and kind, however often asked."""
        body: dict[str, object] = {
            "order_id": notice.order_id,
            "customer_id": notice.customer_id,
            "kind": notice.kind,
            "total_minor": notice.total_minor,
            "currency": notice.currency,
        }
        if notice.kind == "order_cancelled":
            body |= {"reason": notice.reason, "refunded": notice.refunded}
        if notice.kind == "order_shipped":
            body["tracking_number"] = notice.tracking_number
        await self._send("POST", f"{self.notification_url}/notifications", body)

    async def find_shipment(self, order_id: str) -> ShipmentReply | None:
        url = f"{self.shipping_url}/shipments?order_id={order_id}"
        reply = await self._call(ShipmentsReply, "GET", url)
        return reply.items[0] if reply.items else None  # One shipment per order at most.

    async def request_shipment(self, order_id: str, customer_id: str) -> None:
        """The Shipping Service creates one shipment per order, however often asked."""
        body = {"order_id": order_id, "customer_id": customer_id}
        await self._send("POST", f"{self.shipping_url}/shipments", body)

    async def is_ready(self, service: str) -> bool:
        try:
            response = await self.http.get(self.health_urls[service])
        except httpx2.HTTPError:
            return False
        return response.status_code == 200

    async def list_customers(self, limit: int) -> list[CustomerChoice]:
        url = f"{self.customer_url}/customers?limit={limit}"
        return (await self._call(CustomerList, "GET", url)).items

    async def list_products(self, limit: int) -> list[ProductChoice]:
        url = f"{self.inventory_url}/products?limit={limit}"
        return (await self._call(ProductList, "GET", url)).items

    async def place_order(self, order: dict[str, Any], key: str) -> dict[str, Any]:
        """Return the Order Service's answer. A refusal raises OrderRefused with its error."""
        headers = {CORRELATION_ID_HEADER: get_correlation_id() or "", "Idempotency-Key": key}
        try:
            response = await self.http.post(f"{self.order_url}/orders", json=order, headers=headers)
        except httpx2.HTTPError as error:
            raise TemporaryFailure(f"No answer: {type(error).__name__}") from None
        try:
            body = response.json()
        except ValueError:
            body = None
        if response.is_success and isinstance(body, dict):
            return body
        if response.is_server_error or not read_code(response):
            raise TemporaryFailure(f"Answered {response.status_code}")
        error = body["error"]
        raise OrderRefused(
            response.status_code, error["code"], str(error.get("message", "")), error.get("details")
        )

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
            raise TemporaryFailure(f"No answer: {type(error).__name__}") from None
        if response.is_success:
            return response
        code = read_code(response)
        if response.status_code == 409 and code == INSUFFICIENT_STOCK:
            raise InsufficientStock("Not enough stock")
        may_pass = response.is_server_error or response.status_code == TOO_MANY_REQUESTS
        failure = TemporaryFailure if may_pass else ServiceCallFailed
        raise failure(f"Answered {response.status_code} {code}".strip())
