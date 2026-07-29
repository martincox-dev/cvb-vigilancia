from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .models import Decision, ParsedEvent


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    source_event_id TEXT,
                    device_id TEXT,
                    device_name TEXT,
                    alert_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    latitude REAL,
                    longitude REAL,
                    raw_subject TEXT NOT NULL,
                    raw_body TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    should_notify INTEGER NOT NULL,
                    notification_text TEXT,
                    decided_at TEXT NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );

                CREATE INDEX IF NOT EXISTS idx_events_lookup
                    ON events(device_id, alert_type, occurred_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_events_source_event
                    ON events(source, source_event_id);
                """
            )
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(events)").fetchall()
            }
            if "source_event_id" not in columns:
                conn.execute("ALTER TABLE events ADD COLUMN source_event_id TEXT")

    def save_event(self, event: ParsedEvent) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (
                    source, source_event_id, device_id, device_name, alert_type, severity,
                    occurred_at, received_at, latitude, longitude, raw_subject, raw_body
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.source,
                    event.source_event_id,
                    event.device_id,
                    event.device_name,
                    event.alert_type,
                    event.severity,
                    event.occurred_at.isoformat(),
                    event.received_at.isoformat(),
                    event.position.latitude if event.position else None,
                    event.position.longitude if event.position else None,
                    event.raw_subject,
                    event.raw_body,
                ),
            )
            return int(cur.lastrowid)

    def has_source_event(self, source: str, source_event_id: str | None) -> bool:
        if not source_event_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM events
                WHERE source = ?
                  AND source_event_id = ?
                LIMIT 1
                """,
                (source, source_event_id),
            ).fetchone()
            return row is not None

    def save_decision(self, event_id: int, decision: Decision) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions (
                    event_id, status, reason, should_notify, notification_text, decided_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    decision.status,
                    decision.reason,
                    int(decision.should_notify),
                    decision.notification_text,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def has_recent_notified_event(
        self, device_id: str | None, alert_type: str, occurred_at: datetime, minutes: int
    ) -> bool:
        if not device_id:
            return False
        threshold = (occurred_at - timedelta(minutes=minutes)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM events e
                JOIN decisions d ON d.event_id = e.id
                WHERE e.device_id = ?
                  AND e.alert_type = ?
                  AND e.occurred_at >= ?
                  AND d.should_notify = 1
                LIMIT 1
                """,
                (device_id, alert_type, threshold),
            ).fetchone()
            return row is not None

    def count_recent_events(
        self, device_id: str | None, alert_type: str, occurred_at: datetime, minutes: int
    ) -> int:
        if not device_id:
            return 0
        threshold = (occurred_at - timedelta(minutes=minutes)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total
                FROM events
                WHERE device_id = ?
                  AND alert_type = ?
                  AND occurred_at >= ?
                """,
                (device_id, alert_type, threshold),
            ).fetchone()
            return int(row["total"]) if row else 0

    def list_events(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.device_name, e.alert_type, e.occurred_at, d.status, d.reason
                FROM events e
                LEFT JOIN decisions d ON d.event_id = e.id
                ORDER BY e.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(row) for row in rows]
