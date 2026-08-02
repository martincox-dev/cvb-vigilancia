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

    def _event(self, alert_type, when, severity="high"):
        return ParsedEvent(
            source="paj_api",
            source_event_id=None,
            device_id="laser-azul",
            device_name="Socio 24",
            alert_type=alert_type,
            severity=severity,
            occurred_at=when,
            received_at=when,
            position=None,
            raw_subject="test",
            raw_body="test",
        )

    def test_active_window_wraps_midnight(self) -> None:
        # Ventana 23:00–08:00: dentro a las 23:30, 00:30 y 07:30; fuera a las 22:00, 08:30 y 12:00.
        def inside(h, m):
            when = datetime(2026, 7, 29, h, m, tzinfo=ZoneInfo("Europe/Madrid"))
            return evaluate_event(self.config, self.storage, self._event("geofence_exit", when)).should_notify
        for h, m in [(23, 30), (0, 30), (7, 30)]:
            self.assertTrue(inside(h, m), f"{h:02d}:{m:02d} debería estar dentro de ventana")
        for h, m in [(22, 0), (8, 30), (12, 0)]:
            self.assertFalse(inside(h, m), f"{h:02d}:{m:02d} debería estar fuera de ventana")

    def test_geofence_exit_inside_window_alerts(self) -> None:
        # Salida de geovallado DENTRO de horario (03:00) -> alerta.
        when = datetime(2026, 7, 29, 3, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        decision = evaluate_event(self.config, self.storage, self._event("geofence_exit", when))
        self.assertEqual(decision.status, "alerted")
        self.assertTrue(decision.should_notify)
        self.assertIsNotNone(decision.notification_text)

    def test_geofence_exit_outside_window_no_alert(self) -> None:
        # Salida de geovallado FUERA de horario (13:00) -> registrada, sin alerta.
        when = datetime(2026, 7, 29, 13, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        decision = evaluate_event(self.config, self.storage, self._event("geofence_exit", when))
        self.assertEqual(decision.reason, "outside_active_window")
        self.assertFalse(decision.should_notify)

    def test_geofence_enter_never_alerts(self) -> None:
        # La ENTRADA en geovalla no moviliza ni siquiera en horario activo.
        when = datetime(2026, 7, 29, 3, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        decision = evaluate_event(self.config, self.storage, self._event("geofence_enter", when, "low"))
        self.assertFalse(decision.should_notify)
        self.assertEqual(decision.reason, "entry_not_actionable")

    def test_movement_logged_not_alerted_by_default(self) -> None:
        # Modo observación (por defecto): el meneo se registra pero no alerta.
        when = datetime(2026, 7, 29, 2, 0, tzinfo=ZoneInfo("Europe/Madrid"))
        d = evaluate_event(self.config, self.storage, self._event("movement", when, "medium"))
        self.assertEqual(d.status, "logged")
        self.assertEqual(d.reason, "movement_observed_only")
        self.assertFalse(d.should_notify)

    def test_movement_requires_confirmation(self) -> None:
        self.config.movement_alerts_enabled = True  # ruta con alertas activadas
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
