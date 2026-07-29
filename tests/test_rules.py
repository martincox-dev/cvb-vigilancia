from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from cvb_vigilance.config import load_config
from cvb_vigilance.models import ParsedEvent
from cvb_vigilance.rules import evaluate_event
from cvb_vigilance.storage import Storage


class RuleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config/system.example.json")
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".sqlite3")
        self.storage = Storage(self.temp_db.name)

    def tearDown(self) -> None:
        self.temp_db.close()

    def test_ignore_outside_night_window(self) -> None:
        event = ParsedEvent(
            source="paj_email",
            source_event_id=None,
            device_id="laser-azul",
            device_name="Laser Azul",
            alert_type="geofence_exit",
            severity="high",
            occurred_at=datetime(2026, 7, 29, 12, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            received_at=datetime(2026, 7, 29, 12, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            position=None,
            raw_subject="test",
            raw_body="test",
        )
        decision = evaluate_event(self.config, self.storage, event)
        self.assertEqual(decision.reason, "outside_active_window")

    def test_movement_requires_confirmation(self) -> None:
        event = ParsedEvent(
            source="paj_email",
            source_event_id=None,
            device_id="laser-azul",
            device_name="Laser Azul",
            alert_type="movement",
            severity="medium",
            occurred_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            received_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            position=None,
            raw_subject="test",
            raw_body="test",
        )
        first_decision = evaluate_event(self.config, self.storage, event)
        self.assertEqual(first_decision.reason, "awaiting_confirmation")

        self.storage.save_event(event)
        second_event = ParsedEvent(
            source="paj_email",
            source_event_id=None,
            device_id="laser-azul",
            device_name="Laser Azul",
            alert_type="movement",
            severity="medium",
            occurred_at=datetime(2026, 7, 29, 2, 5, tzinfo=ZoneInfo("Europe/Madrid")),
            received_at=datetime(2026, 7, 29, 2, 5, tzinfo=ZoneInfo("Europe/Madrid")),
            position=None,
            raw_subject="test2",
            raw_body="test2",
        )
        second_decision = evaluate_event(self.config, self.storage, second_event)
        self.assertTrue(second_decision.should_notify)


if __name__ == "__main__":
    unittest.main()
