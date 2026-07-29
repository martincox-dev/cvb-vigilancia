# CVB Vigilancia

Primera version de referencia para un sistema de vigilancia orientado a alertas nocturnas en Club de Vela Benicasim.

## Que incluye esta v1

- Ingesta principal desde la API oficial de PAJ.
- Parser configurable para identificar dispositivo, tipo de alerta y coordenadas.
- Motor de reglas con ventana horaria, correlacion basica y deduplicacion.
- Persistencia SQLite para trazabilidad, prevista para ejecutarse en Bunny Magic Containers durante la v1.
- Notificador Telegram por bot para la v1.
- Sincronizacion manual o programable de notificaciones PAJ.

## Arquitectura recomendada

La propuesta completa esta en [docs/architecture.md](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/docs/architecture.md).
La guia de despliegue objetivo esta en [docs/bunny-deployment.md](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/docs/bunny-deployment.md).

## Ejecucion local

1. Copia `config/system.example.json` como `config/system.json`.
   Para Bunny, usa mejor `config/system.bunny.json.example` como base.
2. Crea un bot con `@BotFather`, añade el bot al grupo operativo y localiza el `chat_id`.
3. Crea un `.env` local a partir de `.env.example` o exporta las credenciales manualmente:

```bash
export PAJ_API_EMAIL='tu-email'
export PAJ_API_PASSWORD='tu-password'
export TELEGRAM_BOT_TOKEN='tu-bot-token'
export TELEGRAM_CHAT_ID='tu-chat-id'
```

4. Ajusta dispositivos, reglas y notificador.
5. Arranca el servidor:

```bash
PYTHONPATH=src python3 -m cvb_vigilance.server --config config/system.json --db data.sqlite3
```

6. Sincroniza notificaciones desde PAJ:

```bash
PYTHONPATH=src python3 -m cvb_vigilance.sync_paj --config config/system.json --db data.sqlite3
```

## Panel web (dashboard)

La v1 incluye un panel de solo lectura servido por la propia app, sin framework externo.

- `GET /` — portada HTML con estado global, dispositivos y ultimos eventos. Se autorefresca cada 30 s.
- `GET /health` — comprobacion simple para el contenedor (`{"status":"ok"}`).
- `GET /events` — ultimos eventos en JSON.
- `GET /dashboard/summary` — estado del sistema (API, ultima sync PAJ, ultimo error, Telegram) y salud del dia (eventos, alertados, ignorados por horario, duplicados).
- `GET /dashboard/devices` — estado por dispositivo con `online`, `warning`, `offline`, `riesgo` o `sin_datos`.

El estado de dispositivo es **inferido** a partir de la frescura del ultimo evento y posicion (`status_source: "inferido"`). Umbrales configurables en `config/system.json` bajo `dashboard`:

```json
"dashboard": {
  "online_within_minutes": 60,
  "warning_within_minutes": 360,
  "risk_alert_types": ["geofence_exit", "tamper", "sos"],
  "recent_events_limit": 25
}
```

Si se omite el bloque `dashboard`, se usan esos valores por defecto. Cuando PAJ exponga heartbeat real de dispositivo (`sdevice/car` o equivalente), ese estado sustituira al inferido.

Una vez desplegado, el panel quedaria accesible en `https://vigilancia.cvbenicasim.com`.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```

## Telegram para la v1

- El bot envia con `sendMessage` de Telegram Bot API.
- Para obtener el `chat_id`, añade el bot al grupo, escribe un mensaje y consulta `getUpdates`.
- Si un voluntario tiene Telegram silenciado, esta v1 no puede forzar sonido. Eso se resolvera mas adelante con ACK y escalado a llamada o SMS.

## Notas operativas

- La fuente principal ya no es Gmail sino la API oficial de PAJ.
- La decision actual para la v1 es usar `SQLite` en Bunny con una sola region y una sola instancia.
- No guardes credenciales de PAJ ni claves de Bunny en archivos versionados.
- `config/system.json` ya no se versiona. Es local a cada despliegue o entorno.
- Para despliegue en Bunny, parte de [config/system.bunny.json.example](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/config/system.bunny.json.example).
- Si haces polling programado, usa la idempotencia por `notification_id` ya implementada y no reproceses eventos.

## Despliegue con contenedor

- El proyecto incluye [Dockerfile](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/Dockerfile).
- El arranque para Bunny esta en [scripts/entrypoint.sh](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/scripts/entrypoint.sh).
- La base por defecto se guarda en `/data/cvb-vigilancia/data.sqlite3`.
- El proceso lanza la API y un bucle de sincronizacion PAJ cada `60` segundos por defecto.
- La imagen puede publicarse automaticamente en GHCR mediante [publish-image.yml](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/.github/workflows/publish-image.yml).
- Si `CVB_CONFIG_PATH` no existe, el entrypoint lo genera automaticamente desde `CVB_CONFIG_TEMPLATE_PATH`.
