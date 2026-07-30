from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from cvb_vigilance.config import load_config
from cvb_vigilance.service import VigilanceService
from cvb_vigilance.storage import Storage
from cvb_vigilance.models import ParsedEvent


class ServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config/system.example.json")
        self.temp_db = tempfile.NamedTemporaryFile(suffix=".sqlite3")
        self.storage = Storage(self.temp_db.name)
        self.service = VigilanceService(self.config, self.storage, [])

    def tearDown(self) -> None:
        self.temp_db.close()

    def test_failing_notifier_does_not_break_pipeline(self) -> None:
        from cvb_vigilance.notifiers import Notifier

        class FailingNotifier(Notifier):
            def send(self, text: str) -> None:
                raise RuntimeError("canal caido")

        class RecordingNotifier(Notifier):
            def __init__(self) -> None:
                self.sent: list[str] = []

            def send(self, text: str) -> None:
                self.sent.append(text)

        recording = RecordingNotifier()
        service = VigilanceService(self.config, self.storage, [FailingNotifier(), recording])
        event = ParsedEvent(
            source="paj_api",
            source_event_id="777",
            device_id="laser-azul",
            device_name="Socio 24",
            alert_type="geofence_exit",
            severity="high",
            occurred_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            received_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            position=None,
            raw_subject="Radiusalarm",
            raw_body="",
        )
        # No debe lanzar excepción aunque el primer notificador falle...
        result = service.process_parsed_event(event)
        self.assertEqual(result["decision"]["status"], "alerted")
        # ...y el segundo notificador sí debe haber recibido el mensaje.
        self.assertEqual(len(recording.sent), 1)

    def test_ignore_already_processed_source_event(self) -> None:
        event = ParsedEvent(
            source="paj_api",
            source_event_id="123",
            device_id="laser-azul",
            device_name="Laser Azul",
            alert_type="geofence_exit",
            severity="high",
            occurred_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            received_at=datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid")),
            position=None,
            raw_subject="Radiusalarm",
            raw_body="",
        )
        first = self.service.process_parsed_event(event)
        second = self.service.process_parsed_event(event)
        self.assertEqual(first["decision"]["status"], "alerted")
        self.assertEqual(second["decision"]["reason"], "already_processed")


if __name__ == "__main__":
    unittest.main()
