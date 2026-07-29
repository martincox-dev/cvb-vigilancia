from __future__ import annotations

import re
from zoneinfo import ZoneInfo

from .config import AppConfig
from .models import ParsedEvent, Position, RawEmailEvent, RawPajNotification

COORDINATE_PATTERNS = [
    re.compile(r"(?P<lat>-?\d{1,2}\.\d+)\s*,\s*(?P<lon>-?\d{1,3}\.\d+)"),
    re.compile(
        r"lat(?:itude)?[:= ]+(?P<lat>-?\d{1,2}\.\d+).{0,20}lon(?:gitude)?[:= ]+(?P<lon>-?\d{1,3}\.\d+)",
        re.IGNORECASE | re.DOTALL,
    ),
]


def parse_email_event(config: AppConfig, raw: RawEmailEvent) -> ParsedEvent:
    merged = f"{raw.subject}\n{raw.body}"
    device = _detect_device(config, merged)
    rule = _detect_rule(config, merged)
    position = _extract_position(merged)
    received_at = raw.received_at.astimezone(ZoneInfo(config.timezone))
    return ParsedEvent(
        source="paj_email",
        source_event_id=None,
        device_id=device.device_id if device else None,
        device_name=device.name if device else None,
        alert_type=rule.alert_type if rule else "unknown",
        severity=rule.severity if rule else "unknown",
        occurred_at=received_at,
        received_at=received_at,
        position=position,
        raw_subject=raw.subject,
        raw_body=raw.body,
    )


def parse_paj_notification(config: AppConfig, raw: RawPajNotification) -> ParsedEvent:
    device = _detect_device_by_paj_id(config, raw.device_source_id)
    rule = _detect_paj_rule(config, raw.meldungtyp)
    position = None
    if raw.latitude is not None and raw.longitude is not None:
        position = Position(latitude=raw.latitude, longitude=raw.longitude)
    occurred_at = raw.occurred_at.astimezone(ZoneInfo(config.timezone))
    return ParsedEvent(
        source="paj_api",
        source_event_id=str(raw.notification_id),
        device_id=device.device_id if device else str(raw.device_source_id),
        device_name=device.name if device else f"PAJ {raw.device_source_id}",
        alert_type=rule.alert_type if rule else "unknown",
        severity=rule.severity if rule else "unknown",
        occurred_at=occurred_at,
        received_at=occurred_at,
        position=position,
        raw_subject=raw.title,
        raw_body=raw.message or "",
    )


def _detect_device(config: AppConfig, merged_text: str):
    for device in config.devices:
        if any(matcher.lower() in merged_text.lower() for matcher in device.matchers):
            return device
    return None


def _detect_device_by_paj_id(config: AppConfig, paj_device_id: int):
    for device in config.devices:
        if device.paj_device_ids and paj_device_id in device.paj_device_ids:
            return device
    return None


def _detect_rule(config: AppConfig, merged_text: str):
    for rule in config.email_rules:
        if re.search(rule.pattern, merged_text):
            return rule
    return None


def _detect_paj_rule(config: AppConfig, meldungtyp: int):
    for rule in config.paj_alert_rules:
        if rule.meldungtyp == meldungtyp:
            return rule
    return None


def _extract_position(text: str) -> Position | None:
    for pattern in COORDINATE_PATTERNS:
        match = pattern.search(text)
        if match:
            return Position(
                latitude=float(match.group("lat")),
                longitude=float(match.group("lon")),
            )
    return None
