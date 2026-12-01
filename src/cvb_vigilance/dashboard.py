from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import AppConfig
from .storage import Storage

# Estados de dispositivo expuestos al frontend.
STATUS_ONLINE = "online"
STATUS_WARNING = "warning"
STATUS_OFFLINE = "offline"
STATUS_RISK = "riesgo"
STATUS_NO_DATA = "sin_datos"


def _now(config: AppConfig) -> datetime:
    return datetime.now(ZoneInfo(config.timezone))


def _parse_dt(value: str | None, tz: ZoneInfo) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz)


def _minutes_since(when: datetime | None, now: datetime) -> float | None:
    if when is None:
        return None
    return (now - when).total_seconds() / 60.0


def build_summary(config: AppConfig, storage: Storage, now: datetime | None = None) -> dict:
    tz = ZoneInfo(config.timezone)
    now = now or _now(config)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    last_ok = storage.last_sync_run(status="ok")
    last_error = storage.last_sync_run(status="error")
    last_any = storage.last_sync_run()

    telegram_configured = _telegram_configured(config)

    counts = storage.event_counts_since(today_start)

    failed_deliveries = storage.count_failed_deliveries_since(today_start)

    system_ok = True
    # El sistema se considera degradado si el último intento de sync fue un error...
    if last_any and last_any.get("status") == "error":
        system_ok = False
    # ...o si una alerta que debía notificar NO se entregó por ningún canal (grave).
    if failed_deliveries > 0:
        system_ok = False

    return {
        "system": {
            "api_up": True,
            "status": "ok" if system_ok else "degradado",
            "server_time": now.isoformat(),
            "timezone": config.timezone,
            "active_window": {
                "start": config.active_window.start,
                "end": config.active_window.end,
            },
            "last_sync_ok_at": last_ok.get("finished_at") if last_ok else None,
            "last_sync_processed": last_ok.get("processed_count") if last_ok else None,
            "last_sync_error": _format_sync_error(last_error, last_ok),
            "telegram": {
                "configured": telegram_configured,
                "status": "configurado" if telegram_configured else "no configurado",
                # La comprobación viva de Telegram (getMe) se deja para la fase 2.
                "checked": "config",
            },
        },
        "health": {
            "events_today": int(counts.get("total", 0) or 0),
            "alerted_today": int(counts.get("alerted", 0) or 0),
            "ignored_schedule_today": int(counts.get("ignored_schedule", 0) or 0),
            "duplicated_today": int(counts.get("duplicated", 0) or 0),
            "pending_today": int(counts.get("pending", 0) or 0),
            "failed_deliveries_today": failed_deliveries,
            "since": today_start.isoformat(),
        },
    }


def recent_events(config: AppConfig, storage: Storage) -> dict:
    """Últimos eventos con el nombre de dispositivo ACTUAL del config (no el histórico)."""
    name_by_id = {device.device_id: device.name for device in config.devices}
    events = storage.list_events(limit=config.dashboard.recent_events_limit)
    for event in events:
        current = name_by_id.get(event.get("device_id"))
        if current:
            event["device_name"] = current
    return {"events": events}


def build_devices(config: AppConfig, storage: Storage, now: datetime | None = None) -> dict:
    tz = ZoneInfo(config.timezone)
    now = now or _now(config)
    dash = config.dashboard

    events_by_id = {row["device_id"]: row for row in storage.latest_status_per_device()}
    heartbeats = storage.heartbeats_by_device()

    devices: list[dict] = []
    for device in config.devices:
        event_row = events_by_id.pop(device.device_id, None)
        hb = heartbeats.get(device.device_id)
        paj_id = str(device.paj_device_ids[0]) if device.paj_device_ids else None
        devices.append(_build_device_entry(
            device.device_id, device.name, device.sensitive, event_row, hb, now, tz, dash, paj_id))

    # Dispositivos vistos en eventos pero no declarados en config (p. ej. PAJ nuevos).
    for device_id, event_row in events_by_id.items():
        hb = heartbeats.get(device_id)
        devices.append(_build_device_entry(
            device_id, event_row.get("device_name") or device_id, None, event_row, hb, now, tz, dash,
            device_id))

    devices.sort(key=_device_sort_key)
    return {"devices": devices}


def _build_device_entry(device_id, name, sensitive, event_row, hb, now, tz, dash, paj_id=None) -> dict:
    # Liveness = heartbeat real de PAJ (último contacto GPS). Si no hay, cae a la
    # frescura del último evento (inferido).
    last_contact = _parse_dt(hb.get("last_contact_at"), tz) if hb else None
    last_event_at = _parse_dt(event_row.get("occurred_at"), tz) if event_row else None
    liveness_at = last_contact or last_event_at
    liveness_age = _minutes_since(liveness_at, now)
    event_age = _minutes_since(last_event_at, now)

    last_alert = event_row.get("alert_type") if event_row else None
    severity = event_row.get("severity") if event_row else None
    risk_types = set(dash.risk_alert_types or [])

    status = _classify_status(
        liveness_age, event_age, last_alert, severity,
        dash.online_within_minutes, dash.warning_within_minutes,
        dash.risk_within_minutes, risk_types,
    )

    if last_contact is not None:
        status_source = "heartbeat"
    elif last_event_at is not None:
        status_source = "eventos"
    else:
        status_source = "sin_datos"

    battery = hb.get("battery_level") if hb else None
    low_battery = battery is not None and battery <= dash.low_battery_percent

    # Posición: prioriza el heartbeat (más actual) y cae al último evento.
    position = _position(
        hb.get("latitude") if hb else None,
        hb.get("longitude") if hb else None,
    ) or _position(
        event_row.get("latitude") if event_row else None,
        event_row.get("longitude") if event_row else None,
    )

    source_device_id = (hb.get("source_device_id") if hb else None) or paj_id
    imei = hb.get("imei") if hb else None
    # Identificador visible = IMEI (el que ve el usuario en la app PAJ); si no, el id interno.
    display_id = imei or source_device_id

    return {
        "device_id": device_id,
        "name": name,
        "source_device_id": source_device_id,
        "imei": imei,
        "display_id": display_id,
        "sensitive": sensitive,
        "status": status,
        "status_source": status_source,
        "last_event": last_alert,
        "last_alert_type": last_alert,
        "last_alert_at": last_event_at.isoformat() if last_event_at else None,
        "last_contact_at": last_contact.isoformat() if last_contact else None,
        # last_seen_at = señal de vida usada para el estado (heartbeat o, si no, evento).
        "last_seen_at": liveness_at.isoformat() if liveness_at else None,
        "minutes_since_last_seen": round(liveness_age, 1) if liveness_age is not None else None,
        "battery_level": battery,
        "low_battery": low_battery,
        "position": position,
    }


def _position(lat, lon) -> dict | None:
    if lat is None or lon is None:
        return None
    return {
        "latitude": lat,
        "longitude": lon,
        "map_url": f"https://maps.google.com/?q={lat},{lon}",
    }


def _classify_status(liveness_age, event_age, last_alert, severity,
                     online_max, warning_max, risk_within, risk_types) -> str:
    # "Riesgo" es un overlay: una alerta crítica reciente manda sobre la liveness.
    if event_age is not None and event_age <= risk_within and (
        (last_alert in risk_types) or (severity == "high")
    ):
        return STATUS_RISK
    if liveness_age is None:
        return STATUS_NO_DATA
    if liveness_age <= online_max:
        return STATUS_ONLINE
    if liveness_age <= warning_max:
        return STATUS_WARNING
    return STATUS_OFFLINE


_STATUS_ORDER = {
    STATUS_RISK: 0,
    STATUS_OFFLINE: 1,
    STATUS_WARNING: 2,
    STATUS_NO_DATA: 3,
    STATUS_ONLINE: 4,
}


def _device_sort_key(device: dict):
    return (_STATUS_ORDER.get(device["status"], 9), device["name"].lower())


def _telegram_configured(config: AppConfig) -> bool:
    placeholder_token = "123456789:replace-with-real-token"
    for notifier in config.notifiers:
        if notifier.type != "telegram":
            continue
        if notifier.bot_token and notifier.chat_id and notifier.bot_token != placeholder_token:
            return True
    return False


def _format_sync_error(last_error: dict | None, last_ok: dict | None) -> dict | None:
    if not last_error:
        return None
    # Si hubo un sync correcto posterior al error, no lo mostramos como activo.
    if last_ok and last_ok.get("id", 0) > last_error.get("id", 0):
        return {
            "detail": last_error.get("error_detail"),
            "at": last_error.get("finished_at"),
            "resolved": True,
        }
    return {
        "detail": last_error.get("error_detail"),
        "at": last_error.get("finished_at"),
        "resolved": False,
    }


def render_dashboard_html(config: AppConfig) -> str:
    """Cascarón HTML del panel. Los datos se cargan por fetch a las rutas JSON."""
    return _DASHBOARD_HTML


_DASHBOARD_HTML = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CVB Vigilancia</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<style>
  :root {
    --bg: #0f172a; --panel: #1e293b; --panel-2: #334155; --text: #e2e8f0;
    --muted: #94a3b8; --border: #334155;
    --ok: #22c55e; --warn: #f59e0b; --bad: #ef4444; --risk: #f43f5e; --nodata: #64748b;
    --accent: #38bdf8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    line-height: 1.4;
  }
  header {
    display: flex; align-items: baseline; justify-content: space-between;
    gap: 1rem; padding: 1rem 1.25rem; border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
  }
  header h1 { font-size: 1.15rem; margin: 0; letter-spacing: .3px; }
  header .meta { color: var(--muted); font-size: .8rem; white-space: nowrap; }
  #refresh-btn {
    background: var(--panel); border: 1px solid var(--border); color: var(--text);
    border-radius: 6px; padding: .05rem .45rem; margin-left: .35rem; cursor: pointer;
    font-size: .9rem; line-height: 1.4; vertical-align: middle;
  }
  #refresh-btn:hover { background: var(--panel-2); }
  #refresh-btn.spin { opacity: .5; animation: rot .8s linear infinite; }
  @keyframes rot { to { transform: rotate(360deg); } }
  .head-left { display: flex; align-items: center; gap: .75rem; flex-wrap: wrap; }
  .summary { display: flex; gap: .5rem; flex-wrap: wrap; }
  .summary .chip {
    display: inline-flex; align-items: center; gap: .35rem; font-size: .72rem; font-weight: 600;
    padding: .12rem .5rem; border-radius: 999px; background: var(--panel); border: 1px solid var(--border);
  }
  .summary .chip .dot { width: .5rem; height: .5rem; border-radius: 50%; display: inline-block; }
  main { padding: 1.25rem; max-width: 1100px; margin: 0 auto; }
  h2 { font-size: .8rem; text-transform: uppercase; letter-spacing: .08em;
       color: var(--muted); margin: 1.75rem 0 .75rem; }
  section:first-of-type h2 { margin-top: 0; }
  .grid { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
  .card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: .85rem .95rem;
  }
  .card .label { color: var(--muted); font-size: .72rem; text-transform: uppercase; letter-spacing: .05em; }
  .card .value { font-size: 1.35rem; font-weight: 600; margin-top: .2rem; }
  .card .sub { color: var(--muted); font-size: .78rem; margin-top: .15rem; }
  .pill {
    display: inline-flex; align-items: center; gap: .4rem; font-size: .72rem;
    font-weight: 600; padding: .18rem .5rem; border-radius: 999px;
    text-transform: uppercase; letter-spacing: .04em;
  }
  .dot { width: .55rem; height: .55rem; border-radius: 50%; display: inline-block; }
  .s-online { background: rgba(34,197,94,.15); color: var(--ok); }
  .s-online .dot { background: var(--ok); }
  .s-warning { background: rgba(245,158,11,.15); color: var(--warn); }
  .s-warning .dot { background: var(--warn); }
  .s-offline { background: rgba(239,68,68,.15); color: var(--bad); }
  .s-offline .dot { background: var(--bad); }
  .s-riesgo { background: rgba(244,63,94,.18); color: var(--risk); }
  .s-riesgo .dot { background: var(--risk); animation: pulse 1.2s infinite; }
  .s-sin_datos { background: rgba(100,116,139,.15); color: var(--nodata); }
  .s-sin_datos .dot { background: var(--nodata); }
  @keyframes pulse { 0%,100% { opacity: 1; } 50% { opacity: .35; } }
  table { width: 100%; border-collapse: collapse; font-size: .85rem; }
  .table-wrap {
    overflow: auto; max-height: 420px; border: 1px solid var(--border); border-radius: 10px;
  }
  th, td { text-align: left; padding: .55rem .7rem; border-bottom: 1px solid var(--border); white-space: nowrap; }
  th { color: var(--muted); font-size: .72rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600;
       background: var(--panel); position: sticky; top: 0; z-index: 1; }
  tr:last-child td { border-bottom: none; }
  tbody tr:hover { background: var(--panel-2); }
  .device-grid { display: grid; gap: .75rem; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); }
  .device {
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: .9rem;
    border-left: 3px solid var(--border);
  }
  .device.d-riesgo {
    border-left-color: var(--risk);
    background: linear-gradient(90deg, rgba(244,63,94,.10), var(--panel) 40%);
    box-shadow: 0 0 0 1px rgba(244,63,94,.25);
  }
  .device.d-offline { border-left-color: var(--bad); }
  .device.d-warning { border-left-color: var(--warn); }
  .device.d-online { border-left-color: var(--ok); }
  .device.d-sin_datos { border-left-color: var(--nodata); }
  .device .top { display: flex; align-items: flex-start; justify-content: space-between; gap: .5rem; }
  .device .name { font-weight: 600; }
  .device .dev-id {
    font-size: .68rem; color: var(--muted); margin-top: .1rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .02em;
  }
  .device .row { display: flex; justify-content: space-between; gap: .5rem; margin-top: .5rem;
                 font-size: .8rem; color: var(--muted); }
  .device .row span:last-child { color: var(--text); text-align: right; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  .muted { color: var(--muted); }
  .yes { color: var(--ok); font-weight: 600; }
  .no { color: var(--muted); }
  .bat-low { color: var(--bad); font-weight: 600; }
  .fail { color: var(--bad); font-weight: 700; }
  .banner-error {
    background: rgba(239,68,68,.12); border: 1px solid rgba(239,68,68,.4);
    color: #fecaca; padding: .6rem .8rem; border-radius: 8px; font-size: .82rem; margin-top: .75rem;
  }
  .map-card { border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
  #device-map { height: 420px; background: var(--panel); }
  /* Tiles de OSM son claros; se invierten para un aspecto oscuro. Solo la capa de
     tiles, nunca los marcadores (van en el overlay-pane, sin este filtro). */
  #device-map .leaflet-tile-pane { filter: invert(1) hue-rotate(180deg) brightness(0.92) contrast(0.92) saturate(0.6); }
  .map-legend {
    display: flex; gap: 1rem; flex-wrap: wrap; padding: .6rem .9rem; font-size: .78rem;
    color: var(--muted); border-top: 1px solid var(--border); background: var(--panel);
  }
  .map-legend span { display: inline-flex; align-items: center; gap: .4rem; }
  .map-legend .dot { width: .55rem; height: .55rem; border-radius: 50%; display: inline-block; }
  .map-note { padding: 0 .1rem; font-size: .78rem; color: var(--muted); margin-top: .5rem; }
  /* Leaflet: por defecto viene claro; lo llevamos al tema oscuro del panel. */
  .leaflet-popup-content-wrapper, .leaflet-popup-tip { background: var(--panel-2); color: var(--text); }
  .leaflet-popup-content { margin: .7rem .9rem; font-size: .8rem; }
  .leaflet-popup-content b { font-size: .85rem; }
  .leaflet-container { background: var(--panel); font-family: inherit; }
  .leaflet-control-zoom a {
    background: var(--panel-2) !important; color: var(--text) !important; border-color: var(--border) !important;
  }
  .leaflet-control-attribution { background: rgba(30,41,59,.8) !important; color: var(--muted) !important; }
  .leaflet-control-attribution a { color: var(--accent) !important; }
  .webcam-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
  .webcam-video-wrap { position: relative; background: #000; aspect-ratio: 16/9; }
  .webcam-video-wrap video { width: 100%; height: 100%; object-fit: contain; display: block; }
  .webcam-live {
    display: inline-flex; align-items: center; gap: .4rem; font-size: .72rem; font-weight: 700;
    padding: .18rem .55rem; border-radius: 999px; text-transform: uppercase; letter-spacing: .04em;
    background: rgba(244,63,94,.18); color: var(--risk);
  }
  .webcam-live .dot { width: .5rem; height: .5rem; border-radius: 50%; background: var(--risk); animation: pulse 1.2s infinite; }
  .webcam-overlay {
    position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center;
    justify-content: center; gap: .75rem; background: rgba(0,0,0,.82); color: var(--text); text-align: center;
    padding: 1rem;
  }
  .webcam-overlay .spinner {
    width: 2rem; height: 2rem; border-radius: 50%; border: 3px solid var(--border);
    border-top-color: var(--accent); animation: rot .8s linear infinite;
  }
  .webcam-overlay button {
    background: var(--accent); color: #06222f; border: none; font-weight: 600;
    padding: .5rem 1rem; border-radius: 8px; cursor: pointer; font-size: .85rem;
  }
  .webcam-info {
    display: flex; align-items: center; justify-content: space-between; gap: .75rem;
    padding: .65rem .9rem; font-size: .78rem; color: var(--muted); border-top: 1px solid var(--border);
    flex-wrap: wrap;
  }
  footer { color: var(--muted); font-size: .75rem; text-align: center; padding: 1.5rem 0 2rem; }
</style>
</head>
<body>
<header>
  <div class="head-left">
    <h1>CVB Vigilancia <span class="muted" style="font-weight:400">· Club de Vela Benicàssim</span></h1>
    <div id="device-summary" class="summary"></div>
  </div>
  <div class="meta">
    <span id="clock">—</span> ·
    actualizado <span id="updated">nunca</span>
    <button id="refresh-btn" title="Refrescar desde PAJ ahora">↻</button>
  </div>
</header>
<main>
  <section>
    <h2>Sistema</h2>
    <div class="grid" id="system-cards"></div>
    <div id="sync-error"></div>
    <div id="delivery-banner"></div>
  </section>

  <section>
    <h2>Salud (hoy)</h2>
    <div class="grid" id="health-cards"></div>
  </section>

  <section>
    <h2>Dispositivos</h2>
    <div class="device-grid" id="devices"></div>
  </section>

  <section>
    <h2>Mapa de dispositivos</h2>
    <div class="map-card">
      <div id="device-map"></div>
      <div class="map-legend" id="map-legend"></div>
    </div>
    <div class="map-note" id="map-note"></div>
  </section>

  <section>
    <h2>Últimos eventos</h2>
    <div class="table-wrap">
      <table>
        <thead>
          <tr><th>Hora</th><th>Dispositivo</th><th>Tipo</th><th>Decisión</th><th>Notificó</th></tr>
        </thead>
        <tbody id="events"></tbody>
      </table>
    </div>
  </section>

  <section>
    <h2>Webcam en directo</h2>
    <div class="webcam-card">
      <div class="webcam-video-wrap">
        <video id="webcam-video" muted playsinline controls></video>
        <div id="webcam-overlay" class="webcam-overlay">
          <div class="spinner"></div>
          <p>Conectando con la cámara…</p>
        </div>
      </div>
      <div class="webcam-info">
        <span>📍 Webcam Club de Vela Benicàssim <span id="webcam-live"></span></span>
        <span class="muted">
          <a href="https://streaming.comunitatvalenciana.com/webcam/BenicassimVela/manifest.m3u8"
             target="_blank" rel="noopener">Stream directo ↗</a>
          · Fuente: Comunitat Valenciana Streaming
        </span>
      </div>
    </div>
  </section>
</main>
<footer>Panel de solo lectura · se actualiza cada 30 s</footer>

<script src="https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js"></script>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const REFRESH_MS = 30000;

function el(tag, cls, html) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html !== undefined) n.innerHTML = html;
  return n;
}
function fmtTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return d.toLocaleString("es-ES", { day: "2-digit", month: "2-digit",
    hour: "2-digit", minute: "2-digit" });
}
function ago(min) {
  if (min === null || min === undefined) return "sin datos";
  if (min < 1) return "hace segundos";
  if (min < 60) return "hace " + Math.round(min) + " min";
  const h = Math.floor(min / 60);
  if (h < 24) return "hace " + h + " h";
  return "hace " + Math.floor(h / 24) + " d";
}
const STATUS_LABEL = { online: "Online", warning: "Sin contacto reciente",
  offline: "Offline", riesgo: "Riesgo", sin_datos: "Sin datos" };
function statusPill(status) {
  const label = STATUS_LABEL[status] || status;
  return '<span class="pill s-' + status + '"><span class="dot"></span>' + label + '</span>';
}
function card(label, value, sub) {
  return '<div class="card"><div class="label">' + label + '</div>' +
    '<div class="value">' + value + '</div>' +
    (sub ? '<div class="sub">' + sub + '</div>' : '') + '</div>';
}

async function getJSON(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(path + " -> " + r.status);
  return r.json();
}

async function refresh() {
  try {
    const [summary, devices, events] = await Promise.all([
      getJSON("/dashboard/summary"),
      getJSON("/dashboard/devices"),
      getJSON("/events"),
    ]);
    renderSystem(summary.system);
    renderHealth(summary.health);
    renderDevices(devices.devices || []);
    renderEvents(events.events || []);
    document.getElementById("updated").textContent =
      new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  } catch (e) {
    document.getElementById("updated").textContent = "error de carga";
    console.error(e);
  }
}

function renderSystem(s) {
  const sys = s.status === "ok"
    ? statusPill("online")
    : '<span class="pill s-offline"><span class="dot"></span>Degradado</span>';
  const tg = s.telegram.configured ? statusPill("online")
    : '<span class="pill s-sin_datos"><span class="dot"></span>No configurado</span>';
  const win = s.active_window ? (s.active_window.start + "–" + s.active_window.end) : "—";
  const c = document.getElementById("system-cards");
  c.innerHTML =
    card("Estado", sys, "API levantada") +
    card("Última sync PAJ", fmtTime(s.last_sync_ok_at),
      (s.last_sync_processed != null ? s.last_sync_processed + " notificaciones" : "sin registros")) +
    card("Telegram", tg, s.telegram.checked === "config" ? "según configuración" : "") +
    card("Ventana activa", win, s.timezone || "");
  const errBox = document.getElementById("sync-error");
  if (s.last_sync_error && !s.last_sync_error.resolved) {
    errBox.innerHTML = '<div class="banner-error"><strong>Último error de sync:</strong> ' +
      (s.last_sync_error.detail || "desconocido") + ' <span class="muted">(' +
      fmtTime(s.last_sync_error.at) + ')</span></div>';
  } else {
    errBox.innerHTML = "";
  }
}

function renderHealth(h) {
  const c = document.getElementById("health-cards");
  const failed = h.failed_deliveries_today || 0;
  const failedVal = failed > 0 ? '<span class="fail">' + failed + '</span>' : "0";
  c.innerHTML =
    card("Eventos hoy", h.events_today) +
    card("Alertados", h.alerted_today) +
    card("Envíos fallidos", failedVal) +
    card("Ignorados por horario", h.ignored_schedule_today) +
    card("Duplicados", h.duplicated_today) +
    card("Pendientes", h.pending_today);
  const db = document.getElementById("delivery-banner");
  if (failed > 0) {
    db.innerHTML = '<div class="banner-error"><strong>⚠️ ' + failed +
      ' alerta(s) NO entregada(s) hoy</strong> — la regla decidió avisar pero ningún canal ' +
      '(Telegram) confirmó el envío. Requiere revisión.</div>';
  } else {
    db.innerHTML = "";
  }
}

function renderDevices(devices) {
  const c = document.getElementById("devices");
  renderDeviceSummary(devices);
  renderDeviceMap(devices);
  if (!devices.length) { c.innerHTML = '<div class="muted">Sin dispositivos.</div>'; return; }
  c.innerHTML = devices.map(function (d) {
    const pos = d.position
      ? '<a href="' + d.position.map_url + '" target="_blank" rel="noopener">ver mapa</a>'
      : '<span class="no">—</span>';
    const bat = (d.battery_level == null)
      ? '<span class="no">—</span>'
      : '<span class="' + (d.low_battery ? "bat-low" : "") + '">' + d.battery_level + '%</span>';
    const evt = d.last_alert_type
      ? d.last_alert_type + ' <span class="muted">· ' + fmtTime(d.last_alert_at) + '</span>'
      : '<span class="no">—</span>';
    const src = d.status_source === "eventos"
      ? ' <span class="muted" title="Sin heartbeat; estado inferido por eventos">(inferido)</span>' : '';
    const devId = d.display_id
      ? '<div class="dev-id">ID ' + d.display_id + '</div>' : '';
    return '<div class="device d-' + d.status + '">' +
      '<div class="top"><div class="name-wrap"><span class="name">' + d.name + '</span>' + devId + '</div>' +
      statusPill(d.status) + '</div>' +
      '<div class="row"><span>Contacto</span><span>' + ago(d.minutes_since_last_seen) + src + '</span></div>' +
      '<div class="row"><span>Batería</span><span>' + bat + '</span></div>' +
      '<div class="row"><span>Último evento</span><span>' + evt + '</span></div>' +
      '<div class="row"><span>Posición</span><span>' + pos + '</span></div>' +
      '</div>';
  }).join("");
}

function renderDeviceSummary(devices) {
  const el = document.getElementById("device-summary");
  if (!devices.length) { el.innerHTML = ""; return; }
  const counts = {};
  devices.forEach(function (d) { counts[d.status] = (counts[d.status] || 0) + 1; });
  // Orden operativo: primero lo que exige atención.
  const SHORT = { riesgo: "en riesgo", offline: "offline", warning: "sin contacto",
    sin_datos: "sin datos", online: "ok" };
  const order = ["riesgo", "offline", "warning", "sin_datos", "online"];
  const parts = order.filter(function (s) { return counts[s]; }).map(function (s) {
    return '<span class="chip"><span class="dot" style="background:var(' +
      statusColorVar(s) + ')"></span>' + counts[s] + ' ' + SHORT[s] + '</span>';
  });
  el.innerHTML = parts.join("");
}

function statusColorVar(status) {
  return ({ riesgo: "--risk", offline: "--bad", warning: "--warn",
    online: "--ok", sin_datos: "--nodata" })[status] || "--muted";
}

// Colores reales (Leaflet no entiende variables CSS): deben coincidir con :root.
const STATUS_HEX = { riesgo: "#f43f5e", offline: "#ef4444", warning: "#f59e0b",
  online: "#22c55e", sin_datos: "#64748b" };
const DEFAULT_CENTER = [40.0443, 0.0642]; // Club de Vela Benicàssim
let deviceMap = null;
let deviceMarkers = null;
let mapFitted = false;

function initDeviceMap() {
  if (deviceMap || !window.L || !document.getElementById("device-map")) return;
  deviceMap = L.map("device-map", { attributionControl: true }).setView(DEFAULT_CENTER, 17);
  // Tiles estándar de OpenStreetMap (gratis, sin API key). Se oscurecen por CSS
  // (.leaflet-tile-pane) para encajar con el tema del panel.
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(deviceMap);
  deviceMarkers = L.layerGroup().addTo(deviceMap);
}

function renderDeviceMap(devices) {
  initDeviceMap();
  if (!deviceMap || !deviceMarkers) return;
  deviceMarkers.clearLayers();

  const withPos = devices.filter(function (d) { return d.position; });
  withPos.forEach(function (d) {
    const color = STATUS_HEX[d.status] || "#94a3b8";
    const marker = L.circleMarker([d.position.latitude, d.position.longitude], {
      radius: 9, color: color, weight: 2, fillColor: color, fillOpacity: 0.85,
    });
    marker.bindPopup(
      "<b>" + d.name + "</b><br>" + statusPill(d.status) +
      "<div style='margin-top:.4rem'>Contacto: " + ago(d.minutes_since_last_seen) + "</div>" +
      (d.battery_level != null ? "<div>Batería: " + d.battery_level + "%</div>" : "") +
      "<div style='margin-top:.4rem'><a href='" + d.position.map_url +
      "' target='_blank' rel='noopener'>Ver en Google Maps</a></div>"
    );
    marker.addTo(deviceMarkers);
  });

  if (!mapFitted && withPos.length) {
    const bounds = L.latLngBounds(withPos.map(function (d) { return [d.position.latitude, d.position.longitude]; }));
    deviceMap.fitBounds(bounds, { padding: [30, 30], maxZoom: 18 });
    mapFitted = true; // solo al primer dato real; no reencuadrar en cada refresco de 30s
  }

  const legend = document.getElementById("map-legend");
  legend.innerHTML = Object.keys(STATUS_LABEL).map(function (s) {
    return '<span><span class="dot" style="background:' + STATUS_HEX[s] + '"></span>' + STATUS_LABEL[s] + '</span>';
  }).join("");

  const missing = devices.length - withPos.length;
  const note = document.getElementById("map-note");
  note.textContent = missing > 0
    ? missing + " dispositivo(s) sin posición conocida (no se muestran en el mapa)."
    : "";
}

function renderEvents(events) {
  const t = document.getElementById("events");
  if (!events.length) { t.innerHTML = '<tr><td colspan="5" class="muted">Sin eventos.</td></tr>'; return; }
  const DELIVERY = {
    sent: '<span class="yes">sí</span>',
    failed: '<span class="fail">FALLÓ</span>',
    pending: '<span class="no">…</span>',
    none: '<span class="no">no</span>',
  };
  t.innerHTML = events.map(function (e) {
    const notified = DELIVERY[e.delivery] || (e.notified ? '<span class="yes">sí</span>' : '<span class="no">no</span>');
    return '<tr>' +
      '<td>' + fmtTime(e.occurred_at) + '</td>' +
      '<td>' + (e.device_name || e.device_id || "—") + '</td>' +
      '<td>' + (e.alert_type || "—") + '</td>' +
      '<td>' + (e.status || "—") + '</td>' +
      '<td>' + notified + '</td>' +
      '</tr>';
  }).join("");
}

// Lectura fresca a PAJ bajo demanda: SOLO al abrir/recargar o al pulsar el botón.
// El auto-refresco de 30 s NO llama a PAJ, solo relee de nuestra base.
let pulling = false;
async function pullFresh() {
  if (pulling) return;
  const adminToken = window.prompt("Clave de administración para actualizar los dispositivos:");
  if (!adminToken) return;
  pulling = true;
  const btn = document.getElementById("refresh-btn");
  if (btn) btn.classList.add("spin");
  try {
    const response = await fetch("/dashboard/refresh", {
      method: "POST", cache: "no-store", headers: { "X-Admin-Token": adminToken }
    });
    if (!response.ok) window.alert("No se ha podido actualizar. Comprueba la clave de administración.");
  } catch (e) {
    console.error(e);
  } finally {
    if (btn) btn.classList.remove("spin");
    pulling = false;
    await refresh();
  }
}

// Webcam en directo (stream HLS de la Generalitat). Se conecta una vez al cargar;
// no depende del ciclo de refresco de 30 s del resto del panel.
const WEBCAM_URL = "https://streaming.comunitatvalenciana.com/webcam/BenicassimVela/manifest.m3u8";
let webcamHls = null;

function webcamOverlay(state) {
  const overlay = document.getElementById("webcam-overlay");
  const live = document.getElementById("webcam-live");
  if (state === "playing") {
    overlay.style.display = "none";
    live.innerHTML = '<span class="webcam-live"><span class="dot"></span>En directo</span>';
    return;
  }
  live.innerHTML = "";
  overlay.style.display = "flex";
  if (state === "error") {
    overlay.innerHTML = '<p>⚠️ Stream no disponible ahora mismo.</p>' +
      '<p class="muted" style="font-size:.75rem">La cámara puede estar offline temporalmente.</p>' +
      '<button id="webcam-retry">Reintentar</button>';
    document.getElementById("webcam-retry").addEventListener("click", initWebcam);
  } else {
    overlay.innerHTML = '<div class="spinner"></div><p>Conectando con la cámara…</p>';
  }
}

function initWebcam() {
  const video = document.getElementById("webcam-video");
  webcamOverlay("loading");
  if (webcamHls) { webcamHls.destroy(); webcamHls = null; }
  if (window.Hls && window.Hls.isSupported()) {
    const hls = new Hls({ enableWorker: true });
    webcamHls = hls;
    hls.loadSource(WEBCAM_URL);
    hls.attachMedia(video);
    hls.on(Hls.Events.MANIFEST_PARSED, function () {
      video.play().catch(function () {});
      webcamOverlay("playing");
    });
    hls.on(Hls.Events.ERROR, function (_evt, data) {
      if (data.fatal) webcamOverlay("error");
    });
  } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
    // Safari: HLS nativo, sin hls.js.
    video.src = WEBCAM_URL;
    video.addEventListener("loadedmetadata", function () {
      video.play().catch(function () {});
      webcamOverlay("playing");
    });
    video.addEventListener("error", function () { webcamOverlay("error"); });
  } else {
    webcamOverlay("error");
  }
}

function tick() {
  document.getElementById("clock").textContent =
    new Date().toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
setInterval(tick, 1000); tick();
document.getElementById("refresh-btn").addEventListener("click", pullFresh);
refresh(); // La consulta pública no inicia acciones ni lecturas adicionales de PAJ.
setInterval(refresh, REFRESH_MS); // el ciclo de 30 s solo relee de la base, sin tocar PAJ
initWebcam();
</script>
</body>
</html>
"""
