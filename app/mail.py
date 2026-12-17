import smtplib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from email.message import EmailMessage
from email.policy import SMTP
from time import monotonic

from app.catalogue import RECIPIENTS

SENDER = "router@example.com"
SERVER = ("mailpit", 1025)


class DeliveryError(Exception):
    pass


def submit(mail: EmailMessage) -> None:
    deadline = monotonic() + 10
    smtp = smtplib.SMTP(timeout=10, local_hostname="router.example.com")
    transferring = False

    def remaining():
        seconds = deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError
        smtp.sock.settimeout(seconds)

    try:
        if smtp.connect(*SERVER)[0] != 220:
            raise DeliveryError("not_ready")
        remaining()
        smtp.ehlo_or_helo_if_needed()
        remaining()
        if smtp.mail(SENDER)[0] != 250:
            raise DeliveryError("smtp_rejected")
        remaining()
        if smtp.rcpt(str(mail["To"]))[0] not in (250, 251):
            raise DeliveryError("smtp_rejected")
        remaining()
        if smtp.docmd("DATA")[0] != 354:
            raise DeliveryError("smtp_rejected")
        remaining()
        transferring = True
        # The body is base64, so it cannot contain a leading SMTP dot.
        smtp.send(mail.as_bytes(policy=SMTP) + b".\r\n")
        remaining()
        code, _ = smtp.getreply()
        if 400 <= code < 600:
            raise DeliveryError("smtp_rejected")
        if code != 250:
            raise DeliveryError("delivery_unknown")
    except OSError as exc:
        raise DeliveryError("delivery_unknown" if transferring else "not_ready") from exc
    finally:
        with suppress(OSError):
            smtp.close()


@dataclass
class Delivery:
    request_id: str
    email: str
    message: str
    transport: Callable[[EmailMessage], None] = submit
    attempted: bool = False

    def send_email(self, department: str) -> None:
        if self.attempted:
            raise RuntimeError("Delivery already attempted")
        mail = EmailMessage()
        mail["From"] = SENDER
        mail["To"] = RECIPIENTS[department]
        mail["Reply-To"] = self.email
        mail["Message-ID"] = f"<{self.request_id}@router.example.com>"
        mail["Subject"] = f"[WSKZ] {department}"
        mail.set_content(self.message, charset="utf-8", cte="base64")
        self.attempted = True
        self.transport(mail)
