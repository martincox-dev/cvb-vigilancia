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
2. Crea un bot con `@BotFather`, añade el bot al grupo operativo y localiza el `chat_id`.
3. Exporta las credenciales de PAJ como variables de entorno:

```bash
export PAJ_API_EMAIL='tu-email'
export PAJ_API_PASSWORD='tu-password'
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
- Si haces polling programado, usa la idempotencia por `notification_id` ya implementada y no reproceses eventos.
