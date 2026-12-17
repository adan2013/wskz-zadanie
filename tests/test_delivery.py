from uuid import uuid4

import pytest

from app.mail import Delivery


def test_send_once():
    messages = []
    request_id = str(uuid4())
    delivery = Delivery(
        request_id, "Jan+test@Example.com", "Nie działa mi komputer", messages.append
    )
    delivery.send_email("help_desk")
    with pytest.raises(RuntimeError):
        delivery.send_email("it")
    [mail] = messages
    assert mail["To"] == "help-desk@example.com"
    assert mail["Reply-To"] == "Jan+test@Example.com"
    assert mail["Message-ID"] == f"<{request_id}@router.example.com>"
    assert mail.get_content() == "Nie działa mi komputer\n"


@pytest.mark.parametrize(
    ("stage", "error"),
    [
        ("connect", "not_ready"),
        ("rcpt", "smtp_rejected"),
        ("send", "delivery_unknown"),
        ("getreply", "smtp_rejected"),
        ("close", None),
        ("ok", None),
    ],
)
def test_smtp(monkeypatch, stage, error):
    from unittest.mock import Mock

    from app.mail import DeliveryError

    smtp = Mock()
    monkeypatch.setattr("app.mail.smtplib.SMTP", Mock(return_value=smtp))
    smtp.connect.return_value = (220, b"ok")
    smtp.mail.return_value = (250, b"ok")
    smtp.rcpt.return_value = (250, b"ok")
    smtp.docmd.return_value = (354, b"go")
    smtp.getreply.return_value = (250, b"ok")
    if stage in ("connect", "send", "close"):
        getattr(smtp, stage).side_effect = OSError("closed")
    elif stage != "ok":
        getattr(smtp, stage).return_value = (550, b"rejected")
    delivery = Delivery("id", "Jan@example.com", ".\nBcc: extra@example.org")
    if error:
        with pytest.raises(DeliveryError, match=error):
            delivery.send_email("it")
    else:
        delivery.send_email("it")
        smtp.mail.assert_called_once_with("router@example.com")
        smtp.rcpt.assert_called_once_with("it@example.com")
        assert smtp.send.call_args.args[0].endswith(b"\r\n.\r\n")
    with pytest.raises(RuntimeError):
        delivery.send_email("kadry")
    assert smtp.connect.call_count == 1 and smtp.send.call_count <= 1
