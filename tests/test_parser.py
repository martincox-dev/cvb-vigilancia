from __future__ import annotations

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from cvb_vigilance.config import load_config
from cvb_vigilance.models import RawEmailEvent, RawPajNotification
from cvb_vigilance.parser import parse_email_event, parse_paj_notification


class ParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config/system.example.json")

    def test_parse_device_alert_and_coordinates(self) -> None:
        raw = RawEmailEvent(
            subject="PAJ ALERT geofence Laser Azul",
            body="Device Laser Azul left the zone. Position: 39.9867, -0.0374",
            from_address="alerts@example.com",
            received_at=datetime(2026, 7, 29, 2, 15, tzinfo=ZoneInfo("Europe/Madrid")),
        )
        event = parse_email_event(self.config, raw)
        self.assertEqual(event.device_id, "laser-azul")
        self.assertEqual(event.alert_type, "geofence_exit")
        self.assertIsNotNone(event.position)
        self.assertAlmostEqual(event.position.latitude, 39.9867)

    def test_parse_paj_notification(self) -> None:
        raw = RawPajNotification(
            notification_id=425971681,
            device_source_id=1011371075,
            title="Radiusalarm",
            message=None,
            meldungtyp=11,
            occurred_at=datetime(2026, 7, 29, 2, 15, tzinfo=ZoneInfo("Europe/Madrid")),
            latitude=39.9867,
            longitude=-0.0374,
            is_read=False,
            suppressed=False,
            raw_payload={},
        )
        event = parse_paj_notification(self.config, raw)
        self.assertEqual(event.source, "paj_api")
        self.assertEqual(event.source_event_id, "425971681")
        self.assertEqual(event.device_id, "laser-azul")
        self.assertEqual(event.alert_type, "geofence_exit")


if __name__ == "__main__":
    unittest.main()
