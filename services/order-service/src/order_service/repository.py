"""Stores orders, and the events waiting to be published, in MongoDB."""

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError
from syncbridge_common.events import Event

from order_service.models import Customer, Order, OrderItem, Status
from order_service.service import Position

NEWEST_FIRST = [("created_at", DESCENDING), ("_id", ASCENDING)]


def to_order(document: dict[str, Any]) -> Order:
    return Order(
        id=document["_id"],
        customer=Customer(**document["customer"]),
        items=[OrderItem(**item) for item in document["items"]],
        total_minor=document["total_minor"],
        currency=document["currency"],
        status=document["status"],
        cancellation_reason=document["cancellation_reason"],
        created_at=document["created_at"],
        updated_at=document["updated_at"],
    )


class OrderRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self.database = database
        self.orders = database.orders

    async def create_indexes(self) -> None:
        """Safe to repeat: MongoDB ignores an index that already exists."""
        await self.orders.create_index("idempotency_key", unique=True)
        await self.orders.create_index(NEWEST_FIRST)
        await self.orders.create_index([("customer.id", ASCENDING), *NEWEST_FIRST])
        await self.orders.create_index([("status", ASCENDING), *NEWEST_FIRST])
        await self.orders.create_index(
            [("created_at", ASCENDING)],
            name="unpublished_oldest_first",
            partialFilterExpression={"has_unpublished_events": True},
        )

    async def ping(self) -> None:
        await self.database.command("ping")

    async def add(
        self, order: Order, key: str, request_hash: str, payment_token: str, event: Event
    ) -> bool:
        """Save the order and its event in one document, so neither can exist without the
        other. Return False if the key was already used."""
        document = asdict(order)
        document["_id"] = document.pop("id")
        document |= {
            "idempotency_key": key,
            "request_hash": request_hash,
            "payment_token": payment_token,
            "status_history": [{"status": order.status, "at": order.created_at}],
            "correlation_id": str(event.correlation_id),
            "outbox": [
                {
                    "event_id": str(event.event_id),
                    "event_type": event.event_type,
                    "payload": event.model_dump(mode="json"),
                    "published_at": None,
                }
            ],
            "has_unpublished_events": True,
        }
        try:
            await self.orders.insert_one(document)
        except DuplicateKeyError:
            return False
        return True

    async def find_by_key(self, key: str) -> tuple[Order, str] | None:
        document = await self.orders.find_one({"idempotency_key": key})
        return (to_order(document), document["request_hash"]) if document else None

    async def get(self, order_id: str) -> Order | None:
        document = await self.orders.find_one({"_id": order_id})
        return to_order(document) if document else None

    async def list(
        self, limit: int, after: Position | None, status: str | None, customer_id: str | None
    ) -> list[Order]:
        query: dict[str, Any] = {}
        if status:
            query["status"] = status
        if customer_id:
            query["customer.id"] = customer_id
        if after:
            created_at, order_id = after
            query["$or"] = [
                {"created_at": {"$lt": created_at}},
                {"created_at": created_at, "_id": {"$gt": order_id}},
            ]
        cursor = self.orders.find(query).sort(NEWEST_FIRST).limit(limit)
        return [to_order(document) for document in await cursor.to_list()]

    async def change_status(
        self,
        order_id: str,
        allowed_from: list[Status],
        status: Status,
        reason: str | None,
        now: datetime,
    ) -> Order | None:
        """Checks and changes in one step, so two callers cannot both succeed. Return None if
        the order does not exist or has a status that does not allow the change."""
        document = await self.orders.find_one_and_update(
            {"_id": order_id, "status": {"$in": allowed_from}},
            {
                "$set": {"status": status, "cancellation_reason": reason, "updated_at": now},
                "$push": {"status_history": {"status": status, "at": now}},
            },
            return_document=ReturnDocument.AFTER,
        )
        return to_order(document) if document else None

    async def find_unpublished(self, limit: int) -> list[tuple[str, Event]]:
        """Waiting events with the ID of their order, oldest first."""
        cursor = self.orders.find({"has_unpublished_events": True}, {"outbox": True})
        documents = await cursor.sort("created_at", ASCENDING).limit(limit).to_list()
        return [
            (document["_id"], Event.model_validate(entry["payload"]))
            for document in documents
            for entry in document["outbox"]
            if entry["published_at"] is None
        ]

    async def mark_published(self, order_id: str, event_id: str) -> None:
        # An order has exactly one event, so none are left waiting.
        await self.orders.update_one(
            {"_id": order_id, "outbox.event_id": event_id},
            {
                "$set": {
                    "outbox.$.published_at": datetime.now(UTC),
                    "has_unpublished_events": False,
                }
            },
        )
