from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from cvb_vigilance.config import load_config
from cvb_vigilance.dashboard import build_devices, build_summary
from cvb_vigilance.models import ParsedEvent, Position
from cvb_vigilance.service import VigilanceService
from cvb_vigilance.storage import Storage

TZ = ZoneInfo("Europe/Madrid")


def _event(device_id, name, alert_type, severity, when, position=None, source_id=None):
    return ParsedEvent(
        source="paj_api",
        source_event_id=source_id,
        device_id=device_id,
        device_name=name,
        alert_type=alert_type,
        severity=severity,
        occurred_at=when,
        received_at=when,
        position=position,
        raw_subject="x",
        raw_body="",
    )


class DashboardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config/system.example.json")
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".sqlite3")
        self.storage = Storage(self.temp_db.name)
        self.service = VigilanceService(self.config, self.storage, [])
        self.now = datetime(2026, 7, 29, 18, 0, tzinfo=TZ)

    def tearDown(self) -> None:
        self.temp_db.close()

    def test_device_status_classification(self) -> None:
        # Riesgo: alerta crítica reciente.
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "geofence_exit", "high",
                   self.now - timedelta(minutes=5), Position(40.0, 0.0), "1")
        )
        # Warning: visto hace 3 h (fuera de online, dentro de warning).
        self.service.process_parsed_event(
            _event("optimist-01", "Optimist 01", "movement", "medium",
                   self.now - timedelta(hours=3), None, "2")
        )
        devices = {d["device_id"]: d for d in build_devices(self.config, self.storage, self.now)["devices"]}
        self.assertEqual(devices["laser-azul"]["status"], "riesgo")
        self.assertIsNotNone(devices["laser-azul"]["position"])
        self.assertEqual(devices["optimist-01"]["status"], "warning")

    def test_device_no_data_when_no_events(self) -> None:
        devices = {d["device_id"]: d for d in build_devices(self.config, self.storage, self.now)["devices"]}
        self.assertEqual(devices["laser-azul"]["status"], "sin_datos")
        self.assertIsNone(devices["laser-azul"]["last_seen_at"])

    def test_offline_when_stale(self) -> None:
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "low_battery", "low",
                   self.now - timedelta(hours=12), None, "9")
        )
        devices = {d["device_id"]: d for d in build_devices(self.config, self.storage, self.now)["devices"]}
        self.assertEqual(devices["laser-azul"]["status"], "offline")

    def test_summary_counts_and_sync(self) -> None:
        midday = self.now.replace(hour=13, minute=0)
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "geofence_enter", "low", midday, None, "5")
        )
        self.storage.record_sync_run(
            source="paj_api", status="ok", processed_count=1,
            started_at=self.now - timedelta(minutes=2), finished_at=self.now - timedelta(minutes=2),
        )
        summary = build_summary(self.config, self.storage, self.now)
        self.assertTrue(summary["system"]["api_up"])
        self.assertEqual(summary["system"]["status"], "ok")
        self.assertEqual(summary["system"]["last_sync_processed"], 1)
        self.assertEqual(summary["health"]["events_today"], 1)
        self.assertEqual(summary["health"]["ignored_schedule_today"], 1)

    def test_summary_flags_degraded_on_recent_error(self) -> None:
        self.storage.record_sync_run(
            source="paj_api", status="error", processed_count=0,
            started_at=self.now, finished_at=self.now, error_detail="HTTP 401",
        )
        summary = build_summary(self.config, self.storage, self.now)
        self.assertEqual(summary["system"]["status"], "degradado")
        self.assertFalse(summary["system"]["last_sync_error"]["resolved"])
        self.assertEqual(summary["system"]["last_sync_error"]["detail"], "HTTP 401")


if __name__ == "__main__":
    unittest.main()
