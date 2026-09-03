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

                CREATE TABLE IF NOT EXISTS sync_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    processed_count INTEGER NOT NULL DEFAULT 0,
                    error_detail TEXT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notification_deliveries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 1,
                    error_detail TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES events(id)
                );
                CREATE INDEX IF NOT EXISTS idx_deliveries_event
                    ON notification_deliveries(event_id);

                CREATE TABLE IF NOT EXISTS device_heartbeats (
                    device_id TEXT PRIMARY KEY,
                    source_device_id TEXT,
                    imei TEXT,
                    last_contact_at TEXT,
                    battery_level INTEGER,
                    latitude REAL,
                    longitude REAL,
                    speed REAL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_events_lookup
                    ON events(device_id, alert_type, occurred_at);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_events_source_event
                    ON events(source, source_event_id);
                CREATE INDEX IF NOT EXISTS idx_sync_runs_finished
                    ON sync_runs(finished_at);
                """
            )
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(events)").fetchall()
            }
            if "source_event_id" not in columns:
                conn.execute("ALTER TABLE events ADD COLUMN source_event_id TEXT")
            hb_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(device_heartbeats)").fetchall()
            }
            if "imei" not in hb_columns:
                conn.execute("ALTER TABLE device_heartbeats ADD COLUMN imei TEXT")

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
                SELECT
                    e.id,
                    e.device_id,
                    e.device_name,
                    e.alert_type,
                    e.severity,
                    e.occurred_at,
                    e.latitude,
                    e.longitude,
                    d.status,
                    d.reason,
                    d.should_notify AS notified,
                    (SELECT COUNT(*) FROM notification_deliveries nd
                        WHERE nd.event_id = e.id AND nd.status = 'sent') AS delivered_count,
                    (SELECT COUNT(*) FROM notification_deliveries nd
                        WHERE nd.event_id = e.id AND nd.status = 'failed') AS failed_count
                FROM events e
                LEFT JOIN decisions d ON d.event_id = e.id
                ORDER BY e.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            events = []
            for row in rows:
                e = dict(row)
                if e.get("notified"):
                    # Estado de ENTREGA real (no solo intención): sí / fallo / pendiente.
                    e["delivery"] = "sent" if e["delivered_count"] else (
                        "failed" if e["failed_count"] else "pending"
                    )
                else:
                    e["delivery"] = "none"
                events.append(e)
            return events

    def record_delivery(
        self, *, event_id: int, channel: str, status: str, attempts: int,
        error_detail: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notification_deliveries (
                    event_id, channel, status, attempts, error_detail, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_id, channel, status, int(attempts), error_detail, datetime.now(UTC).isoformat()),
            )

    def count_failed_deliveries_since(self, since: datetime) -> int:
        """Alertas que debían notificar pero NO se entregaron por ningún canal, desde `since`."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total FROM events e
                JOIN decisions d ON d.event_id = e.id AND d.should_notify = 1
                WHERE e.occurred_at >= ?
                  AND NOT EXISTS (
                      SELECT 1 FROM notification_deliveries nd
                      WHERE nd.event_id = e.id AND nd.status = 'sent'
                  )
                  AND EXISTS (
                      SELECT 1 FROM notification_deliveries nd WHERE nd.event_id = e.id
                  )
                """,
                (since.isoformat(),),
            ).fetchone()
            return int(row["total"]) if row else 0

    def record_sync_run(
        self,
        *,
        source: str,
        status: str,
        processed_count: int,
        started_at: datetime,
        finished_at: datetime,
        error_detail: str | None = None,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO sync_runs (
                    source, status, processed_count, error_detail, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    source,
                    status,
                    int(processed_count),
                    error_detail,
                    started_at.isoformat(),
                    finished_at.isoformat(),
                ),
            )
            return int(cur.lastrowid)

    def last_sync_run(self, status: str | None = None) -> dict | None:
        query = "SELECT * FROM sync_runs"
        params: tuple = ()
        if status is not None:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY id DESC LIMIT 1"
        with self._connect() as conn:
            row = conn.execute(query, params).fetchone()
            return dict(row) if row else None

    def latest_status_per_device(self) -> list[dict]:
        """Return the most recent stored event for each known device_id."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.device_id, e.device_name, e.alert_type, e.severity,
                       e.occurred_at, e.received_at, e.latitude, e.longitude
                FROM events e
                JOIN (
                    SELECT device_id, MAX(occurred_at) AS max_occurred
                    FROM events
                    WHERE device_id IS NOT NULL
                    GROUP BY device_id
                ) last
                  ON last.device_id = e.device_id
                 AND last.max_occurred = e.occurred_at
                GROUP BY e.device_id
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def upsert_heartbeat(
        self,
        *,
        device_id: str,
        source_device_id: str | None,
        last_contact_at: datetime | None,
        battery_level: int | None,
        latitude: float | None,
        longitude: float | None,
        speed: float | None,
        imei: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO device_heartbeats (
                    device_id, source_device_id, imei, last_contact_at, battery_level,
                    latitude, longitude, speed, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    source_device_id = excluded.source_device_id,
                    imei = excluded.imei,
                    last_contact_at = excluded.last_contact_at,
                    battery_level = excluded.battery_level,
                    latitude = excluded.latitude,
                    longitude = excluded.longitude,
                    speed = excluded.speed,
                    updated_at = excluded.updated_at
                """,
                (
                    device_id,
                    source_device_id,
                    imei,
                    last_contact_at.isoformat() if last_contact_at else None,
                    battery_level,
                    latitude,
                    longitude,
                    speed,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def heartbeats_by_device(self) -> dict[str, dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM device_heartbeats").fetchall()
            return {row["device_id"]: dict(row) for row in rows}

    def export_device_events(self, device_id: str) -> list[dict]:
        """Todo el histórico (eventos+decisión+entregas) de un dispositivo, para archivar."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    e.id, e.source, e.source_event_id, e.device_id, e.device_name,
                    e.alert_type, e.severity, e.occurred_at, e.received_at,
                    e.latitude, e.longitude, e.raw_subject, e.raw_body,
                    d.status, d.reason, d.should_notify, d.notification_text, d.decided_at
                FROM events e
                LEFT JOIN decisions d ON d.event_id = e.id
                WHERE e.device_id = ?
                ORDER BY e.id ASC
                """,
                (device_id,),
            ).fetchall()
            events = [dict(row) for row in rows]
            deliveries = conn.execute(
                """
                SELECT nd.* FROM notification_deliveries nd
                JOIN events e ON e.id = nd.event_id
                WHERE e.device_id = ?
                ORDER BY nd.id ASC
                """,
                (device_id,),
            ).fetchall()
            heartbeat = conn.execute(
                "SELECT * FROM device_heartbeats WHERE device_id = ?", (device_id,)
            ).fetchone()
            return {
                "device_id": device_id,
                "events": events,
                "notification_deliveries": [dict(row) for row in deliveries],
                "heartbeat": dict(heartbeat) if heartbeat else None,
            }

    def purge_device(self, device_id: str) -> dict:
        """Borra TODO el rastro de un dispositivo (eventos, decisiones, entregas, heartbeat).

        Pensado para decommission: llamar SIEMPRE después de exportar
        (export_device_events) si se quiere conservar el histórico archivado.
        """
        with self._connect() as conn:
            event_ids = [
                row["id"] for row in conn.execute(
                    "SELECT id FROM events WHERE device_id = ?", (device_id,)
                ).fetchall()
            ]
            deliveries_deleted = 0
            decisions_deleted = 0
            if event_ids:
                placeholders = ",".join("?" * len(event_ids))
                deliveries_deleted = conn.execute(
                    f"DELETE FROM notification_deliveries WHERE event_id IN ({placeholders})",
                    event_ids,
                ).rowcount
                decisions_deleted = conn.execute(
                    f"DELETE FROM decisions WHERE event_id IN ({placeholders})",
                    event_ids,
                ).rowcount
            events_deleted = conn.execute(
                "DELETE FROM events WHERE device_id = ?", (device_id,)
            ).rowcount
            heartbeats_deleted = conn.execute(
                "DELETE FROM device_heartbeats WHERE device_id = ?", (device_id,)
            ).rowcount
            return {
                "events_deleted": events_deleted,
                "decisions_deleted": decisions_deleted,
                "deliveries_deleted": deliveries_deleted,
                "heartbeats_deleted": heartbeats_deleted,
            }

    def event_counts_since(self, since: datetime) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN d.status = 'alerted' THEN 1 ELSE 0 END), 0) AS alerted,
                    COALESCE(SUM(CASE WHEN d.reason = 'outside_active_window' THEN 1 ELSE 0 END), 0)
                        AS ignored_schedule,
                    COALESCE(SUM(CASE WHEN d.reason = 'deduplicated' THEN 1 ELSE 0 END), 0)
                        AS duplicated,
                    COALESCE(SUM(CASE WHEN d.status = 'ignored' THEN 1 ELSE 0 END), 0) AS ignored_total,
                    COALESCE(SUM(CASE WHEN d.status = 'pending' THEN 1 ELSE 0 END), 0) AS pending
                FROM events e
                LEFT JOIN decisions d ON d.event_id = e.id
                WHERE e.occurred_at >= ?
                """,
                (since.isoformat(),),
            ).fetchone()
            return dict(row) if row else {}
