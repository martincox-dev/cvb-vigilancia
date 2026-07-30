from __future__ import annotations

import sys

from .config import AppConfig
from .models import ParsedEvent, RawEmailEvent, RawPajNotification
from .notifiers import Notifier
from .parser import parse_email_event, parse_paj_notification
from .rules import evaluate_event
from .storage import Storage


class VigilanceService:
    def __init__(self, config: AppConfig, storage: Storage, notifiers: list[Notifier]) -> None:
        self.config = config
        self.storage = storage
        self.notifiers = notifiers

    def process_raw_email(self, raw_email: RawEmailEvent) -> dict:
        event = parse_email_event(self.config, raw_email)
        return self.process_parsed_event(event)

    def process_raw_paj_notification(self, raw_notification: RawPajNotification) -> dict:
        event = parse_paj_notification(self.config, raw_notification)
        return self.process_parsed_event(event)

    def process_parsed_event(self, event: ParsedEvent) -> dict:
        if self.storage.has_source_event(event.source, event.source_event_id):
            return {
                "event_id": None,
                "event": _serialize_event(event),
                "decision": {
                    "status": "ignored",
                    "reason": "already_processed",
                    "should_notify": False,
                    "notification_text": None,
                },
            }
        decision = evaluate_event(self.config, self.storage, event)
        event_id = self.storage.save_event(event)
        self.storage.save_decision(event_id, decision)
        if decision.should_notify and decision.notification_text:
            for notifier in self.notifiers:
                try:
                    notifier.send(decision.notification_text)
                except Exception as exc:  # noqa: BLE001
                    # Un canal caído (p. ej. Telegram) no debe tumbar el sync ni impedir
                    # los demás notificadores. Se registra para que sea visible en logs.
                    print(
                        f"[notifier-error] {type(notifier).__name__}: {exc}",
                        file=sys.stderr,
                        flush=True,
                    )
        return {
            "event_id": event_id,
            "event": _serialize_event(event),
            "decision": {
                "status": decision.status,
                "reason": decision.reason,
                "should_notify": decision.should_notify,
                "notification_text": decision.notification_text,
            },
        }


def _serialize_event(event: ParsedEvent) -> dict:
    payload = {
        "source": event.source,
        "source_event_id": event.source_event_id,
        "device_id": event.device_id,
        "device_name": event.device_name,
        "alert_type": event.alert_type,
        "severity": event.severity,
        "occurred_at": event.occurred_at.isoformat(),
        "received_at": event.received_at.isoformat(),
        "raw_subject": event.raw_subject,
    }
    if event.position:
        payload["position"] = {
            "latitude": event.position.latitude,
            "longitude": event.position.longitude,
        }
    else:
        payload["position"] = None
    return payload
