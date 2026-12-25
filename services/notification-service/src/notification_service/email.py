"""Writes the emails. Plain text, so that every mail program shows them the same way."""

from email.message import EmailMessage

from notification_service.models import Notification

SIGNATURE = "SyncBridge demo shop\n(A simulated email from a portfolio project.)"
REASONS = {
    "payment_declined": "the payment was declined",
    "insufficient_stock": "an item ran out of stock",
}


def format_rupees(paise: int) -> str:
    """₹1,23,45,678.00: Indian grouping puts commas after the thousands, then every two digits."""
    rupees, rest = divmod(paise, 100)
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*groups, tail]) + f".{rest:02d}"


def compose(notification: Notification, name: str, address: str, sender: str) -> EmailMessage:
    reference = notification.order_id[:8].upper()
    total = format_rupees(notification.total_minor)
    if notification.kind == "order_confirmed":
        subject = f"Your order {reference} is confirmed"
        text = (
            f"Thank you for your order {reference}. Your payment of {total} was received, "
            "and your order is confirmed."
        )
    elif notification.kind == "order_shipped":
        subject = f"Your order {reference} is on its way"
        text = (
            f"Good news: your order {reference} has been shipped. "
            f"Its tracking number is {notification.tracking_number}."
        )
    elif notification.kind == "order_delivered":
        subject = f"Your order {reference} has been delivered"
        text = f"Your order {reference} has been delivered. We hope you enjoy it."
    else:
        subject = f"Your order {reference} was cancelled"
        because = REASONS.get(notification.reason or "")
        text = f"Your order {reference} was cancelled"
        text += f" because {because}." if because else "."
        if notification.refunded:
            text += f" Your payment of {total} has been refunded."
        elif notification.reason == "payment_declined":
            text += " You have not been charged."

    message = EmailMessage()
    message["From"] = sender
    message["To"] = address
    message["Subject"] = subject
    # The same for every attempt, so that a mail program can recognise a repeated email.
    message["Message-ID"] = f"<{notification.id}@syncbridge.local>"
    message.set_content(f"Hello {name},\n\n{text}\n\n{SIGNATURE}\n", cte="quoted-printable")
    return message
