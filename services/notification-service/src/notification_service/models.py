"""Business data and errors. Nothing here knows about HTTP, PostgreSQL or email servers."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Kind = Literal["order_confirmed", "order_cancelled", "order_shipped", "order_delivered"]
Status = Literal["pending", "sent", "exhausted"]


@dataclass(frozen=True)
class Notification:
    """What is needed to write one email. Holds IDs only: the customer's name and address are
    read from the Customer Service when the email is sent, and never stored here."""

    id: str
    order_id: str
    customer_id: str
    kind: Kind
    total_minor: int
    currency: str
    reason: str | None
    refunded: bool
    attempts: int
    tracking_number: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class Record:
    id: str
    order_id: str
    customer_id: str
    kind: Kind
    total_minor: int
    currency: str
    reason: str | None
    refunded: bool
    status: Status
    attempts: int
    last_error: str | None
    correlation_id: str
    created_at: datetime
    sent_at: datetime | None
    next_attempt_at: datetime | None = None
    tracking_number: str | None = None


@dataclass(frozen=True)
class Recipient:
    name: str
    email: str


class CannotSend(Exception):
    """Sending again will not help, such as when the customer does not exist."""


class TryLater(Exception):
    """The mail server or the Customer Service did not answer as expected."""
