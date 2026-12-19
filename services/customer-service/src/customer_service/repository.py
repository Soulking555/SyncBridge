"""Stores customers in MongoDB."""

import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from pymongo import ASCENDING, DESCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from customer_service.models import Customer, CustomerOrder, EmailExists
from customer_service.service import Position


def to_customer(document: dict[str, Any]) -> Customer:
    return Customer(id=document.pop("_id"), **document)


class CustomerRepository:
    def __init__(self, database: AsyncDatabase) -> None:
        self.database = database
        self.customers = database.customers
        self.orders = database.customer_orders

    async def create_indexes(self) -> None:
        """Safe to repeat: MongoDB ignores an index that already exists."""
        await self.customers.create_index("email", unique=True)
        await self.customers.create_index([("created_at", DESCENDING), ("_id", ASCENDING)])
        await self.orders.create_index(
            [("customer_id", ASCENDING), ("order_id", ASCENDING)], unique=True
        )

    async def ping(self) -> None:
        await self.database.command("ping")

    async def add(self, customer: Customer) -> None:
        document = asdict(customer)
        document["_id"] = document.pop("id")
        try:
            await self.customers.insert_one(document)
        except DuplicateKeyError:
            # Not chained: the driver's message contains the email.
            raise EmailExists from None

    async def get(self, customer_id: str) -> Customer | None:
        document = await self.customers.find_one({"_id": customer_id})
        return to_customer(document) if document else None

    async def update(self, customer_id: str, changes: dict[str, Any]) -> Customer | None:
        try:
            document = await self.customers.find_one_and_update(
                {"_id": customer_id}, {"$set": changes}, return_document=ReturnDocument.AFTER
            )
        except DuplicateKeyError:
            raise EmailExists from None
        return to_customer(document) if document else None

    async def list(self, limit: int, after: Position | None) -> list[Customer]:
        query: dict[str, Any] = {}
        if after:
            created_at, customer_id = after
            query = {
                "$or": [
                    {"created_at": {"$lt": created_at}},
                    {"created_at": created_at, "_id": {"$gt": customer_id}},
                ]
            }
        cursor = self.customers.find(query).sort([("created_at", DESCENDING), ("_id", ASCENDING)])
        return [to_customer(document) for document in await cursor.limit(limit).to_list()]

    async def add_order(self, order: CustomerOrder) -> bool:
        """Return False if this order was already saved for the customer."""
        try:
            await self.orders.insert_one({"_id": str(uuid.uuid4()), **asdict(order)})
        except DuplicateKeyError:
            return False
        return True

    async def get_order(self, customer_id: str, order_id: str) -> CustomerOrder:
        document = await self.orders.find_one(
            {"customer_id": customer_id, "order_id": order_id}, {"_id": False}
        )
        return CustomerOrder(**document)

    async def summarize(self, customer_id: str) -> tuple[int, int, datetime | None]:
        """Order count, total spent and latest confirmation time."""
        cursor = await self.orders.aggregate(
            [
                {"$match": {"customer_id": customer_id}},
                {
                    "$group": {
                        "_id": None,
                        "count": {"$sum": 1},
                        "total": {"$sum": "$total_minor"},
                        "last": {"$max": "$confirmed_at"},
                    }
                },
            ]
        )
        for group in await cursor.to_list():
            return group["count"], group["total"], group["last"]
        return 0, 0, None
