"""Onboarding de dispositivos PAJ/Salind nuevos para CVB Vigilancia.

Qué hace (para cada dispositivo de PAJ que NO esté ya en la config):
  1. Lee su posición actual (last_points).
  2. Crea una geovalla ~20 m centrada en esa posición, con trigger_leave=1
     (aviso de salida) y trigger_enter=1, copiando el formato de Socio 24.
  3. Añade el dispositivo a config/system.bunny.json.example (nombre + paj_device_ids).

SEGURO POR DEFECTO: en dry-run no escribe NADA (ni geovalla en PAJ ni config).
Usa --commit para ejecutar de verdad. NUNCA toca dispositivos ya configurados.

Requiere PAJ_API_EMAIL / PAJ_API_PASSWORD en el entorno.

Uso:
  python3 onboard_devices.py                 # dry-run, muestra qué haría
  python3 onboard_devices.py --commit        # crea geovallas + actualiza config
  # nombres: edita ROSTER (IMEI -> nombre) abajo, o deja que use el IMEI.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, "src")
from cvb_vigilance.config import PajApiConfig  # noqa: E402
from cvb_vigilance.paj_api import PajApiClient  # noqa: E402

CONFIG_PATH = "config/system.bunny.json.example"
GEOFENCE_RADIUS_M = 20
TZ = ZoneInfo("Europe/Madrid")

# IMEI -> nombre a mostrar. Los que falten usan el IMEI como nombre temporal.
ROSTER: dict[str, str] = {
    # IMEI -> nombre. Rellenar antes de --commit; solo se dan de alta los que tengan nombre.
    # "9175424384": "Socio 27",
}


def circle_polygon(center_lat: float, center_lng: float, radius_m: float, n: int = 60):
    """Polígono [lng,lat] que aproxima un círculo (formato de la geovalla PAJ)."""
    lat_deg = radius_m / 111_320.0
    lng_deg = radius_m / (111_320.0 * math.cos(math.radians(center_lat)))
    pts = []
    for i in range(n):
        ang = 2 * math.pi * i / n
        lat = center_lat + lat_deg * math.cos(ang)
        lng = center_lng + lng_deg * math.sin(ang)
        pts.append([lng, lat])
    pts.append(pts[0])  # cerrar el anillo (como Socio 24)
    return pts


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "device"


def build_geofence_payload(name: str, center_lat: float, center_lng: float):
    coords = circle_polygon(center_lat, center_lng, GEOFENCE_RADIUS_M)
    options = json.dumps(
        {
            "color": "#222428",
            "fillColor": "#222428",
            "radius": str(GEOFENCE_RADIUS_M),
            "center": f"[{center_lng},{center_lat}]",
            "opacity": 0.25,
        }
    )
    return {
        "name": f"{name} {GEOFENCE_RADIUS_M}m",
        "shape_type": 1,
        "coordinates": json.dumps(coords),
        "options": options,
        "trigger_enter": 1,
        "trigger_leave": 1,  # <-- el aviso de SALIDA
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--commit", action="store_true", help="ejecuta de verdad (por defecto dry-run)")
    args = ap.parse_args()
    dry = not args.commit
    mode = "DRY-RUN (no escribe nada)" if dry else "COMMIT (crea geovallas + edita config)"
    print(f"== Onboarding dispositivos PAJ — {mode} ==\n")

    cfg = PajApiConfig(
        base_url="https://api.paj-gps.com",
        email_env="PAJ_API_EMAIL",
        password_env="PAJ_API_PASSWORD",
    )
    client = PajApiClient(cfg)
    token = client.login()
    ctx = ssl.create_default_context()

    def api(path, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"accept": "application/json", "Authorization": f"Bearer {token}", "User-Agent": "curl/8.7.1"}
        if data:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(urllib.parse.urljoin(cfg.base_url, path), data=data, headers=h, method=method)
        with urllib.request.urlopen(r, context=ctx, timeout=25) as x:
            return json.loads(x.read())

    config = json.loads(Path(CONFIG_PATH).read_text(encoding="utf-8"))
    configured_ids = {pid for d in config["devices"] for pid in (d.get("paj_device_ids") or [])}
    print(f"Ya en config: {sorted(configured_ids)}")

    devices = api("/api/v1/device")["success"]
    new_devices = [d for d in devices if d["id"] not in configured_ids]
    print(f"Dispositivos en PAJ no configurados: {[d['id'] for d in new_devices]}\n")

    added = 0
    for d in new_devices:
        dev_id, imei = d["id"], str(d["imei"])
        name = ROSTER.get(imei)
        if name is None:
            print(f"  ⏭  id={dev_id} imei={imei}: sin nombre asignado (ROSTER) -> se salta")
            continue
        pts = api(f"/api/v1/trackerdata/{dev_id}/last_points?lastPoints=1").get("success", [])
        if not pts or pts[0].get("lat") is None:
            print(f"  ⏭  id={dev_id} imei={imei} ({name}): SIN posición todavía -> se salta "
                  f"(sácalo a la calle / colócalo y vuelve a lanzar)")
            continue
        lat, lng = float(pts[0]["lat"]), float(pts[0]["lng"])
        t = datetime.fromtimestamp(int(pts[0]["dateunix"]), tz=TZ)
        payload = build_geofence_payload(name, lat, lng)
        print(f"  ➕ id={dev_id} imei={imei} nombre={name!r}")
        print(f"       posición actual {lat:.6f},{lng:.6f} (últ. {t:%d/%m %H:%M}) -> geovalla {GEOFENCE_RADIUS_M}m ahí")
        if dry:
            print(f"       [dry-run] POST /geofence/{dev_id} name={payload['name']!r} trigger_leave=1")
            print(f"       [dry-run] añadir a config: device_id={slugify(name)} paj_device_ids=[{dev_id}]")
        else:
            api(f"/api/v1/geofence/{dev_id}", "POST", payload)
            config["devices"].append({
                "device_id": slugify(name),
                "name": name,
                "matchers": [name, imei],
                "paj_device_ids": [dev_id],
                "sensitive": True,
            })
            print("       ✅ geovalla creada + añadido a config")
        added += 1

    if not dry and added:
        Path(CONFIG_PATH).write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nconfig actualizado ({added} dispositivos). Ahora: tests + commit + push + deploy.")
    else:
        print(f"\n{added} dispositivo(s) listos para onboarding. (dry-run: no se ha escrito nada.)")


if __name__ == "__main__":
    main()
