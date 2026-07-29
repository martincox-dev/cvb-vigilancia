from __future__ import annotations

import email
import imaplib
from datetime import datetime
from email.message import Message
from zoneinfo import ZoneInfo

from .models import RawEmailEvent
from .service import VigilanceService


def poll_once(
    service: VigilanceService,
    host: str,
    username: str,
    password: str,
    mailbox: str = "INBOX",
    timezone_name: str = "Europe/Madrid",
) -> int:
    processed = 0
    client = imaplib.IMAP4_SSL(host)
    try:
        client.login(username, password)
        client.select(mailbox)
        status, data = client.search(None, "UNSEEN")
        if status != "OK":
            return 0
        for message_id in data[0].split():
            status, msg_data = client.fetch(message_id, "(RFC822)")
            if status != "OK":
                continue
            parsed = email.message_from_bytes(msg_data[0][1])
            raw_event = RawEmailEvent(
                subject=_decode_header(parsed.get("Subject", "")),
                body=_extract_body(parsed),
                from_address=parsed.get("From", ""),
                received_at=datetime.now(ZoneInfo(timezone_name)),
            )
            service.process_raw_email(raw_event)
            processed += 1
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass
        client.logout()
    return processed


def _decode_header(value: str) -> str:
    return str(email.header.make_header(email.header.decode_header(value)))


def _extract_body(message: Message) -> str:
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                return payload.decode(charset, errors="replace")
    payload = message.get_payload(decode=True) or b""
    charset = message.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")
