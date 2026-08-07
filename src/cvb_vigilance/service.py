from __future__ import annotations

import sys
import time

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
                self._deliver(event_id, notifier, decision.notification_text)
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

    def test_notifiers(self) -> dict:
        """Envía un mensaje de PRUEBA por cada canal y devuelve el resultado real.

        Herramienta de operación para verificar la entrega (p. ej. tras un redeploy).
        No es una alerta ni se registra como entrega de un evento.
        """
        from datetime import datetime
        from zoneinfo import ZoneInfo

        now = datetime.now(ZoneInfo(self.config.timezone))
        text = (
            "🔧 PRUEBA CVB Vigilancia\n"
            "Comprobación de canal. NO es una alerta real.\n"
            f"{now:%d/%m/%Y %H:%M:%S}"
        )
        results = []
        for notifier in self.notifiers:
            channel = type(notifier).__name__
            try:
                notifier.send(text)
                results.append({"channel": channel, "ok": True})
            except Exception as exc:  # noqa: BLE001
                results.append({"channel": channel, "ok": False, "error": str(exc)})
        return {"tested": len(results), "results": results}

    def _deliver(self, event_id: int, notifier: Notifier, text: str) -> None:
        """Envía por un canal con reintentos y PERSISTE el resultado real de la entrega.

        Un fallo no tumba el sync ni impide los demás canales; queda registrado
        (sent/failed) para poder auditar si una alerta llegó de verdad.
        """
        channel = type(notifier).__name__
        attempts = max(1, self.config.notification_retries)
        delay = self.config.notification_retry_delay_seconds
        last_error: str | None = None
        for attempt in range(1, attempts + 1):
            try:
                notifier.send(text)
                self.storage.record_delivery(
                    event_id=event_id, channel=channel, status="sent", attempts=attempt
                )
                return
            except Exception as exc:  # noqa: BLE001
                last_error = f"{type(exc).__name__}: {exc}"
                print(
                    f"[notifier-error] {channel} intento {attempt}/{attempts}: {last_error}",
                    file=sys.stderr,
                    flush=True,
                )
                if attempt < attempts and delay > 0:
                    time.sleep(delay)
        self.storage.record_delivery(
            event_id=event_id, channel=channel, status="failed",
            attempts=attempts, error_detail=last_error,
        )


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
