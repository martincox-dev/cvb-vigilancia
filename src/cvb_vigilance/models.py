from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(slots=True)
class Device:
    device_id: str
    name: str
    matchers: list[str]
    paj_device_ids: list[int] | None = None
    sensitive: bool = True


@dataclass(slots=True)
class EmailRule:
    pattern: str
    alert_type: str
    severity: str


@dataclass(slots=True)
class PajAlertRule:
    meldungtyp: int
    alert_type: str
    severity: str


@dataclass(slots=True)
class Position:
    latitude: float
    longitude: float


@dataclass(slots=True)
class RawEmailEvent:
    subject: str
    body: str
    from_address: str
    received_at: datetime


@dataclass(slots=True)
class RawPajNotification:
    notification_id: int
    device_source_id: int
    title: str
    message: str | None
    meldungtyp: int
    occurred_at: datetime
    latitude: float | None
    longitude: float | None
    is_read: bool
    suppressed: bool
    raw_payload: dict


@dataclass(slots=True)
class ParsedEvent:
    source: str
    source_event_id: str | None
    device_id: str | None
    device_name: str | None
    alert_type: str
    severity: str
    occurred_at: datetime
    received_at: datetime
    position: Position | None
    raw_subject: str
    raw_body: str


@dataclass(slots=True)
class Decision:
    status: str
    reason: str
    should_notify: bool
    notification_text: str | None = None
