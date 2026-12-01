from __future__ import annotations

import argparse
import hmac
import json
import os
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .config import load_config
from .dashboard import build_devices, build_summary, recent_events, render_dashboard_html
from .models import RawEmailEvent
from .notifiers import build_notifiers
from .paj_api import refresh_now, sync_latest_notifications
from .service import VigilanceService
from .storage import Storage


def create_handler(service: VigilanceService):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/" or path == "/index.html":
                self._html_response(HTTPStatus.OK, render_dashboard_html(service.config))
                return
            if path == "/health":
                self._json_response(HTTPStatus.OK, {"status": "ok"})
                return
            if path == "/events":
                self._json_response(
                    HTTPStatus.OK, recent_events(service.config, service.storage)
                )
                return
            if path == "/dashboard/summary":
                self._json_response(
                    HTTPStatus.OK, build_summary(service.config, service.storage)
                )
                return
            if path == "/dashboard/devices":
                self._json_response(
                    HTTPStatus.OK, build_devices(service.config, service.storage)
                )
                return
            if path == "/sync/paj":
                if not self._authorize_mutation():
                    return
                try:
                    result = sync_latest_notifications(service, service.config)
                except Exception as exc:  # noqa: BLE001
                    self._json_response(
                        HTTPStatus.BAD_GATEWAY,
                        {"error": "sync_failed", "detail": str(exc)},
                    )
                    return
                self._json_response(HTTPStatus.OK, {"processed": len(result), "results": result})
                return
            self._json_response(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._authorize_mutation():
                return
            if path == "/dashboard/refresh":
                self._json_response(HTTPStatus.OK, refresh_now(service, service.config))
                return
            if path == "/dashboard/test-telegram":
                self._json_response(HTTPStatus.OK, service.test_notifiers())
                return
            if path == "/admin/purge-device":
                self._handle_purge_device(parse_qs(parsed.query))
                return
            if path != "/ingest/email":
                self._json_response(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
                raw_event = RawEmailEvent(
                    subject=payload["subject"],
                    body=payload["body"],
                    from_address=payload.get("from_address", ""),
                    received_at=datetime.fromisoformat(payload["received_at"]),
                )
                result = service.process_raw_email(raw_event)
            except Exception as exc:  # noqa: BLE001
                self._json_response(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "invalid_payload", "detail": str(exc)},
                )
                return
            self._json_response(HTTPStatus.OK, result)

        def _authorize_mutation(self) -> bool:
            expected = os.environ.get("CVB_ADMIN_TOKEN", "")
            supplied = self.headers.get("X-Admin-Token", "")
            if not expected or not hmac.compare_digest(supplied, expected):
                self._json_response(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return False
            return True

        def _handle_purge_device(self, query: dict) -> None:
            """Borra el rastro completo de un dispositivo DECOMISIONADO (fuera de config).

            Protegido por CVB_ADMIN_TOKEN (env var). Nunca opera sobre un
            device_id que siga en la config activa: evita borrar por error
            un barco que todavía se está vigilando.
            """
            admin_token = os.environ.get("CVB_ADMIN_TOKEN")
            if not admin_token:
                self._json_response(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "admin_disabled", "detail": "CVB_ADMIN_TOKEN no configurado"},
                )
                return
            provided = self.headers.get("X-Admin-Token")
            if provided != admin_token:
                self._json_response(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            device_id = (query.get("device_id") or [None])[0]
            if not device_id:
                self._json_response(
                    HTTPStatus.BAD_REQUEST, {"error": "missing_device_id"}
                )
                return
            active_ids = {d.device_id for d in service.config.devices}
            if device_id in active_ids:
                self._json_response(
                    HTTPStatus.CONFLICT,
                    {"error": "device_still_active",
                     "detail": f"{device_id} sigue en la config activa; quítalo primero y redespliega"},
                )
                return
            export = service.storage.export_device_events(device_id)
            if not export["events"] and not export["heartbeat"]:
                self._json_response(
                    HTTPStatus.NOT_FOUND, {"error": "no_data", "device_id": device_id}
                )
                return
            purged = service.storage.purge_device(device_id)
            self._json_response(HTTPStatus.OK, {"exported": export, "purged": purged})

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _json_response(self, status: HTTPStatus, payload: dict) -> None:
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def _html_response(self, status: HTTPStatus, html: str) -> None:
            encoded = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="CVB vigilance server")
    parser.add_argument("--config", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    config = load_config(args.config)
    storage = Storage(args.db)
    notifiers = build_notifiers(config.notifiers)
    service = VigilanceService(config, storage, notifiers)

    server = ThreadingHTTPServer((args.host, args.port), create_handler(service))
    print(f"Listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
