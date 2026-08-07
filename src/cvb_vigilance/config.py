from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .models import Device, EmailRule, PajAlertRule


@dataclass(slots=True)
class TimeWindow:
    start: str
    end: str


@dataclass(slots=True)
class NotifierConfig:
    type: str
    url: str | None = None
    bot_token: str | None = None
    chat_id: str | None = None
    parse_mode: str | None = None
    disable_notification: bool = False
    timeout_seconds: int = 5


@dataclass(slots=True)
class PajApiConfig:
    base_url: str
    email_env: str
    password_env: str
    language: str = "en"
    timezone: str = "Europe/Madrid"
    poll_limit: int = 50
    verify_tls: bool = True


@dataclass(slots=True)
class DashboardConfig:
    # Umbrales sobre el heartbeat real de PAJ (último contacto GPS del dispositivo).
    # El tracker duerme muchas horas cuando el barco está quieto (huecos de 11h+ observados),
    # así que "online" es holgado. Un problema real (corte de batería/tamper) llega como
    # alerta propia de PAJ, no como silencio, por lo que no dependemos del umbral para eso.
    online_within_minutes: int = 1440  # 24 h
    warning_within_minutes: int = 4320  # 72 h
    # Ventana para marcar "riesgo" por una alerta crítica reciente (evento, no heartbeat).
    risk_within_minutes: int = 60
    risk_alert_types: list[str] | None = None
    low_battery_percent: int = 20
    recent_events_limit: int = 25

    def __post_init__(self) -> None:
        if self.risk_alert_types is None:
            self.risk_alert_types = ["geofence_exit", "tamper", "sos"]


@dataclass(slots=True)
class AppConfig:
    timezone: str
    active_window: TimeWindow
    dedupe_minutes: int
    movement_confirmation_window_minutes: int
    movement_confirmation_count: int
    movement_alerts_enabled: bool
    notification_retries: int
    notification_retry_delay_seconds: float
    devices: list[Device]
    email_rules: list[EmailRule]
    paj_alert_rules: list[PajAlertRule]
    paj_api: PajApiConfig | None
    notifiers: list[NotifierConfig]
    dashboard: DashboardConfig


def load_config(path: str | Path) -> AppConfig:
    raw = _resolve_env_placeholders(json.loads(Path(path).read_text(encoding="utf-8")))
    devices = [Device(**device) for device in raw["devices"]]
    rules = [EmailRule(**rule) for rule in raw["email_rules"]]
    paj_rules = [PajAlertRule(**rule) for rule in raw.get("paj_alert_rules", [])]
    notifiers = [NotifierConfig(**item) for item in raw["notifiers"]]
    paj_api = PajApiConfig(**raw["paj_api"]) if raw.get("paj_api") else None
    dashboard = DashboardConfig(**raw.get("dashboard", {}))
    return AppConfig(
        timezone=raw["timezone"],
        active_window=TimeWindow(**raw["active_window"]),
        dedupe_minutes=raw["dedupe_minutes"],
        movement_confirmation_window_minutes=raw["movement_confirmation_window_minutes"],
        movement_confirmation_count=raw["movement_confirmation_count"],
        movement_alerts_enabled=raw.get("movement_alerts_enabled", False),
        notification_retries=raw.get("notification_retries", 3),
        notification_retry_delay_seconds=raw.get("notification_retry_delay_seconds", 3),
        devices=devices,
        email_rules=rules,
        paj_alert_rules=paj_rules,
        paj_api=paj_api,
        notifiers=notifiers,
        dashboard=dashboard,
    )


def _resolve_env_placeholders(value):
    if isinstance(value, dict):
        return {key: _resolve_env_placeholders(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_env_placeholders(item) for item in value]
    if isinstance(value, str) and value.startswith("env:"):
        env_name = value[4:]
        resolved = os.environ.get(env_name)
        if resolved is None:
            raise RuntimeError(f"Missing environment variable referenced from config: {env_name}")
        return resolved
    return value
