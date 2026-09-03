from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from cvb_vigilance.models import Decision, ParsedEvent
from cvb_vigilance.storage import Storage

TZ = ZoneInfo("Europe/Madrid")


def _event(device_id, alert_type="geofence_exit", source_id="1"):
    when = datetime(2026, 8, 30, 23, 44, tzinfo=TZ)
    return ParsedEvent(
        source="paj_api",
        source_event_id=source_id,
        device_id=device_id,
        device_name="Socio 216",
        alert_type=alert_type,
        severity="high",
        occurred_at=when,
        received_at=when,
        position=None,
        raw_subject="Radiusalarm",
        raw_body="",
    )


class StorageDecommissionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".sqlite3")
        self.storage = Storage(self.temp_db.name)

    def tearDown(self) -> None:
        self.temp_db.close()

    def _seed_device(self, device_id: str, source_id: str = "1") -> int:
        event_id = self.storage.save_event(_event(device_id, source_id=source_id))
        self.storage.save_decision(
            event_id, Decision(status="alerted", reason="rule_matched", should_notify=True,
                                notification_text="x")
        )
        self.storage.record_delivery(event_id=event_id, channel="TelegramNotifier",
                                      status="sent", attempts=1)
        self.storage.upsert_heartbeat(
            device_id=device_id, source_device_id="1011376112", imei="9175424384",
            last_contact_at=datetime(2026, 8, 30, 23, 55, tzinfo=TZ),
            battery_level=80, latitude=40.0445, longitude=0.0641, speed=0,
        )
        return event_id

    def test_export_then_purge_removes_all_traces(self) -> None:
        self._seed_device("socio-216", source_id="216-1")
        self._seed_device("socio-194", source_id="194-1")  # otro dispositivo: no debe verse afectado

        export = self.storage.export_device_events("socio-216")
        self.assertEqual(len(export["events"]), 1)
        self.assertEqual(export["events"][0]["device_id"], "socio-216")
        self.assertIsNotNone(export["heartbeat"])
        self.assertEqual(len(export["notification_deliveries"]), 1)

        purged = self.storage.purge_device("socio-216")
        self.assertEqual(purged["events_deleted"], 1)
        self.assertEqual(purged["decisions_deleted"], 1)
        self.assertEqual(purged["deliveries_deleted"], 1)
        self.assertEqual(purged["heartbeats_deleted"], 1)

        # socio-216 ha desaparecido por completo...
        after = self.storage.export_device_events("socio-216")
        self.assertEqual(after["events"], [])
        self.assertIsNone(after["heartbeat"])
        self.assertEqual(self.storage.list_events(limit=50), self.storage.list_events(limit=50))
        remaining = [e for e in self.storage.list_events(limit=50) if e["device_id"] == "socio-216"]
        self.assertEqual(remaining, [])

        # ...pero el otro dispositivo sigue intacto.
        other = self.storage.export_device_events("socio-194")
        self.assertEqual(len(other["events"]), 1)
        self.assertIsNotNone(other["heartbeat"])

    def test_purge_unknown_device_is_a_noop(self) -> None:
        purged = self.storage.purge_device("does-not-exist")
        self.assertEqual(purged, {
            "events_deleted": 0, "decisions_deleted": 0,
            "deliveries_deleted": 0, "heartbeats_deleted": 0,
        })


if __name__ == "__main__":
    unittest.main()
