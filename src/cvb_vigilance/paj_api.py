from __future__ import annotations

import json
import os
import ssl
import urllib.parse
import urllib.request
from urllib.error import HTTPError
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import AppConfig, PajApiConfig
from .models import RawPajNotification


class PajApiClient:
    def __init__(self, config: PajApiConfig) -> None:
        self.config = config
        self._ssl_context = ssl.create_default_context()
        if not config.verify_tls:
            self._ssl_context.check_hostname = False
            self._ssl_context.verify_mode = ssl.CERT_NONE

    def login(self) -> str:
        email = os.environ.get(self.config.email_env)
        password = os.environ.get(self.config.password_env)
        if not email or not password:
            raise RuntimeError(
                f"Missing PAJ credentials in env vars {self.config.email_env} / {self.config.password_env}"
            )
        payload = json.dumps(
            {
                "email": email,
                "password": password,
                "language": self.config.language,
                "timezone": self.config.timezone,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            urllib.parse.urljoin(self.config.base_url, "/api/v1/login"),
            data=payload,
            headers={
                "accept": "application/json",
                "Content-Type": "application/json",
                # Match the successful manual curl path more closely.
                "User-Agent": "curl/8.7.1",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, context=self._ssl_context, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"PAJ login failed with HTTP {exc.code}: {detail or exc.reason}"
            ) from exc
        token = raw.get("success", {}).get("token")
        if not token:
            raise RuntimeError(f"PAJ login returned no token: {raw}")
        return token

    def fetch_notifications(self, token: str, limit: int | None = None) -> list[RawPajNotification]:
        params = {}
        if limit:
            params["noOfNotification"] = str(limit)
        url = urllib.parse.urljoin(self.config.base_url, "/api/v1/notifications")
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={
                "accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "curl/8.7.1",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, context=self._ssl_context, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"PAJ notifications fetch failed with HTTP {exc.code}: {detail or exc.reason}"
            ) from exc
        items = raw.get("success", [])
        return [self._to_notification(item) for item in items]

    def fetch_devices(self, token: str) -> dict[int, str]:
        """Mapa id_interno -> IMEI (el identificador que ve el usuario en la app PAJ)."""
        url = urllib.parse.urljoin(self.config.base_url, "/api/v1/device")
        request = urllib.request.Request(
            url,
            headers={
                "accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "curl/8.7.1",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, context=self._ssl_context, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"PAJ device list fetch failed with HTTP {exc.code}: {detail or exc.reason}"
            ) from exc
        result: dict[int, str] = {}
        for item in raw.get("success", []):
            if item.get("id") is None:
                continue
            imei = item.get("imei") or item.get("name")
            if imei:
                result[int(item["id"])] = str(imei)
        return result

    def fetch_last_point(self, token: str, device_source_id: int) -> dict | None:
        """Último punto GPS del dispositivo: heartbeat real (contacto, batería, posición)."""
        path = f"/api/v1/trackerdata/{device_source_id}/last_points"
        url = f"{urllib.parse.urljoin(self.config.base_url, path)}?{urllib.parse.urlencode({'lastPoints': '1'})}"
        request = urllib.request.Request(
            url,
            headers={
                "accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "curl/8.7.1",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, context=self._ssl_context, timeout=20) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"PAJ last_points fetch failed with HTTP {exc.code}: {detail or exc.reason}"
            ) from exc
        items = raw.get("success", [])
        if not items:
            return None
        point = items[0]
        return {
            "dateunix": int(point["dateunix"]) if point.get("dateunix") is not None else None,
            "battery_level": point.get("battery_level"),
            "latitude": float(point["lat"]) if point.get("lat") is not None else None,
            "longitude": float(point["lng"]) if point.get("lng") is not None else None,
            "speed": point.get("speed"),
        }

    def _to_notification(self, item: dict) -> RawPajNotification:
        occurred_at = datetime.fromtimestamp(
            int(item["dateunix"]),
            tz=ZoneInfo(self.config.timezone),
        )
        return RawPajNotification(
            notification_id=int(item["id"]),
            device_source_id=int(item["iddevice"]),
            title=item.get("bezeichnung") or "PAJ notification",
            message=item.get("meldung"),
            meldungtyp=int(item["meldungtyp"]),
            occurred_at=occurred_at,
            latitude=float(item["lat"]) if item.get("lat") is not None else None,
            longitude=float(item["lng"]) if item.get("lng") is not None else None,
            is_read=bool(item.get("isread")),
            suppressed=bool(item.get("suppressed")),
            raw_payload=item,
        )


def sync_latest_notifications(service, config: AppConfig) -> list[dict]:
    if not config.paj_api:
        raise RuntimeError("PAJ API config is missing")
    started_at = datetime.now(ZoneInfo(config.timezone))
    results: list[dict] = []
    try:
        client = PajApiClient(config.paj_api)
        token = client.login()
        notifications = client.fetch_notifications(token, limit=config.paj_api.poll_limit)
        for notification in sorted(notifications, key=lambda item: item.notification_id):
            results.append(service.process_raw_paj_notification(notification))
        try:
            refresh_device_heartbeats(service, config, client, token)
        except Exception:  # noqa: BLE001
            # Heartbeat es best-effort: su fallo no invalida el sync de notificaciones.
            pass
    except Exception as exc:  # noqa: BLE001
        service.storage.record_sync_run(
            source="paj_api",
            status="error",
            processed_count=len(results),
            started_at=started_at,
            finished_at=datetime.now(ZoneInfo(config.timezone)),
            error_detail=str(exc),
        )
        raise
    service.storage.record_sync_run(
        source="paj_api",
        status="ok",
        processed_count=len(results),
        started_at=started_at,
        finished_at=datetime.now(ZoneInfo(config.timezone)),
    )
    return results


def refresh_now(service, config: AppConfig, min_interval_seconds: int = 15) -> dict:
    """Lectura fresca a PAJ bajo demanda (al abrir/recargar el panel).

    Con anti-abuso: si el último sync fue hace menos de `min_interval_seconds`,
    no vuelve a llamar a PAJ (evita machacar su API si se recarga a lo loco).
    """
    last = service.storage.last_sync_run()
    if last and last.get("finished_at"):
        try:
            finished = datetime.fromisoformat(last["finished_at"])
            age = (datetime.now(ZoneInfo(config.timezone)) - finished).total_seconds()
            if age < min_interval_seconds:
                return {"ok": True, "skipped": "recent_sync", "age_seconds": round(age)}
        except ValueError:
            pass
    try:
        results = sync_latest_notifications(service, config)
        return {"ok": True, "processed": len(results)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def refresh_device_heartbeats(service, config: AppConfig, client: PajApiClient, token: str) -> None:
    """Consulta el último punto GPS de cada dispositivo y guarda su heartbeat real."""
    tz = ZoneInfo(config.timezone)
    try:
        imei_by_id = client.fetch_devices(token)
    except Exception:  # noqa: BLE001
        imei_by_id = {}
    for device in config.devices:
        for paj_id in device.paj_device_ids or []:
            point = client.fetch_last_point(token, paj_id)
            if point is None:
                continue
            last_contact = (
                datetime.fromtimestamp(point["dateunix"], tz=tz)
                if point.get("dateunix")
                else None
            )
            service.storage.upsert_heartbeat(
                device_id=device.device_id,
                source_device_id=str(paj_id),
                imei=imei_by_id.get(paj_id),
                last_contact_at=last_contact,
                battery_level=point.get("battery_level"),
                latitude=point.get("latitude"),
                longitude=point.get("longitude"),
                speed=point.get("speed"),
            )
            break  # primer paj_device_id con datos
