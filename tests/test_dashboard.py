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

    def _heartbeat(self, device_id, minutes_ago, battery=100, source_id="1011371075"):
        self.storage.upsert_heartbeat(
            device_id=device_id,
            source_device_id=source_id,
            last_contact_at=self.now - timedelta(minutes=minutes_ago),
            battery_level=battery,
            latitude=40.0,
            longitude=0.0,
            speed=0,
        )

    def _devices(self):
        return {d["device_id"]: d for d in build_devices(self.config, self.storage, self.now)["devices"]}

    def test_online_from_fresh_heartbeat(self) -> None:
        # Heartbeat reciente => online, aunque el último evento sea antiguo.
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "geofence_enter", "low",
                   self.now - timedelta(days=2), None, "1")
        )
        self._heartbeat("laser-azul", minutes_ago=10, battery=95)
        d = self._devices()["laser-azul"]
        self.assertEqual(d["status"], "online")
        self.assertEqual(d["status_source"], "heartbeat")
        self.assertEqual(d["battery_level"], 95)
        self.assertFalse(d["low_battery"])

    def test_online_through_normal_sleep(self) -> None:
        # El tracker duerme horas; 11 h de silencio sigue siendo "online".
        self._heartbeat("laser-azul", minutes_ago=11 * 60)
        self.assertEqual(self._devices()["laser-azul"]["status"], "online")

    def test_warning_when_heartbeat_stale(self) -> None:
        self._heartbeat("laser-azul", minutes_ago=36 * 60)  # 36 h (entre 24 y 72)
        self.assertEqual(self._devices()["laser-azul"]["status"], "warning")

    def test_offline_when_heartbeat_very_stale(self) -> None:
        self._heartbeat("laser-azul", minutes_ago=96 * 60)  # 4 días > 72 h
        self.assertEqual(self._devices()["laser-azul"]["status"], "offline")

    def test_low_battery_flag(self) -> None:
        self._heartbeat("laser-azul", minutes_ago=5, battery=12)
        d = self._devices()["laser-azul"]
        self.assertTrue(d["low_battery"])

    def test_risk_overlay_beats_liveness(self) -> None:
        # Alerta crítica reciente => riesgo, aunque el heartbeat esté fresco.
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "geofence_exit", "high",
                   self.now - timedelta(minutes=5), Position(40.0, 0.0), "9")
        )
        self._heartbeat("laser-azul", minutes_ago=1)
        self.assertEqual(self._devices()["laser-azul"]["status"], "riesgo")

    def test_no_data_without_heartbeat_or_events(self) -> None:
        d = self._devices()["laser-azul"]
        self.assertEqual(d["status"], "sin_datos")
        self.assertEqual(d["status_source"], "sin_datos")

    def test_fallback_to_events_without_heartbeat(self) -> None:
        # Sin heartbeat pero con evento reciente => estado inferido por eventos.
        self.service.process_parsed_event(
            _event("laser-azul", "Laser Azul", "geofence_enter", "low",
                   self.now - timedelta(minutes=30), None, "5")
        )
        d = self._devices()["laser-azul"]
        self.assertEqual(d["status"], "online")
        self.assertEqual(d["status_source"], "eventos")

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
