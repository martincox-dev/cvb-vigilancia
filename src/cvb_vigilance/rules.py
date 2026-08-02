from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .config import AppConfig
from .models import Decision, ParsedEvent
from .storage import Storage


def evaluate_event(config: AppConfig, storage: Storage, event: ParsedEvent) -> Decision:
    if event.alert_type == "unknown":
        return Decision(
            status="ignored",
            reason="unknown_alert_type",
            should_notify=False,
        )

    if not _is_in_active_window(config, event.occurred_at):
        return Decision(
            status="ignored",
            reason="outside_active_window",
            should_notify=False,
        )

    if event.alert_type == "low_battery":
        return Decision(
            status="logged",
            reason="maintenance_only",
            should_notify=False,
        )

    if event.alert_type == "geofence_enter":
        # La ENTRADA en geovalla se registra pero no moviliza: solo nos importa la salida.
        return Decision(
            status="logged",
            reason="entry_not_actionable",
            should_notify=False,
        )

    if storage.has_recent_notified_event(
        event.device_id, event.alert_type, event.occurred_at, config.dedupe_minutes
    ):
        return Decision(
            status="suppressed",
            reason="deduplicated",
            should_notify=False,
        )

    if event.alert_type == "movement":
        if not config.movement_alerts_enabled:
            # Modo observación: el meneo se registra pero NO alerta por Telegram.
            return Decision(
                status="logged",
                reason="movement_observed_only",
                should_notify=False,
            )
        recent_count = storage.count_recent_events(
            event.device_id,
            event.alert_type,
            event.occurred_at,
            config.movement_confirmation_window_minutes,
        )
        total_with_current = recent_count + 1
        if total_with_current < config.movement_confirmation_count:
            return Decision(
                status="pending",
                reason="awaiting_confirmation",
                should_notify=False,
            )

    message = _build_notification_text(event)
    return Decision(
        status="alerted",
        reason="rule_matched",
        should_notify=True,
        notification_text=message,
    )


def _is_in_active_window(config: AppConfig, occurred_at: datetime) -> bool:
    local_time = occurred_at.astimezone(ZoneInfo(config.timezone)).time()
    start_h, start_m = [int(chunk) for chunk in config.active_window.start.split(":")]
    end_h, end_m = [int(chunk) for chunk in config.active_window.end.split(":")]
    current_minutes = local_time.hour * 60 + local_time.minute
    start_minutes = start_h * 60 + start_m
    end_minutes = end_h * 60 + end_m
    if start_minutes <= end_minutes:
        return start_minutes <= current_minutes < end_minutes
    # Ventana que cruza medianoche (p. ej. 23:00–08:00).
    return current_minutes >= start_minutes or current_minutes < end_minutes


def _build_notification_text(event: ParsedEvent) -> str:
    parts = [
        "ALERTA CVB",
        f"barco={event.device_name or 'desconocido'}",
        f"tipo={event.alert_type}",
        f"hora={event.occurred_at.strftime('%Y-%m-%d %H:%M:%S %Z')}",
    ]
    if event.position:
        parts.append(f"gps={event.position.latitude},{event.position.longitude}")
        parts.append(
            "mapa="
            f"https://maps.google.com/?q={event.position.latitude},{event.position.longitude}"
        )
    return " | ".join(parts)
