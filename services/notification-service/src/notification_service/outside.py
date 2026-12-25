"""The two things outside this service: the Customer Service and the mail server."""

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

import httpx2
from pydantic import SecretStr

from notification_service.models import CannotSend, Recipient, TryLater


class CustomerDirectory:
    def __init__(self, http: httpx2.AsyncClient, url: str) -> None:
        self.http = http
        self.url = url

    async def find(self, customer_id: str) -> Recipient:
        try:
            response = await self.http.get(f"{self.url}/api/v1/customers/{customer_id}")
        except httpx2.HTTPError as error:
            raise TryLater(f"Customer Service unreachable: {type(error).__name__}") from None
        if response.status_code == 404:
            raise CannotSend("The customer does not exist")
        if response.status_code != 200:
            raise TryLater(f"Customer Service answered {response.status_code}")
        customer = response.json()
        return Recipient(customer["name"], customer["email"])


class MailServer:
    """Speaks SMTP, which every email provider accepts. Mailpit needs no sign-in or TLS."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str | None,
        password: SecretStr | None,
        starttls: bool,
        timeout_seconds: float,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.starttls = starttls
        self.timeout_seconds = timeout_seconds

    async def send(self, message: EmailMessage) -> None:
        try:
            await asyncio.to_thread(self._send, message)
        except smtplib.SMTPResponseException as error:
            raise TryLater(f"Mail server answered {error.smtp_code}") from None
        except (OSError, smtplib.SMTPException) as error:
            raise TryLater(f"Mail server unreachable: {type(error).__name__}") from None

    def _send(self, message: EmailMessage) -> None:
        with smtplib.SMTP(self.host, self.port, timeout=self.timeout_seconds) as smtp:
            if self.starttls:
                smtp.starttls(context=ssl.create_default_context())
            if self.username and self.password:
                smtp.login(self.username, self.password.get_secret_value())
            smtp.send_message(message)
