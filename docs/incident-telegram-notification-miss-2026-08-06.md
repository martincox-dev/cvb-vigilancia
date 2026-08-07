# Incidente: alerta marcada como notificada pero no recibida en Telegram

Fecha del incidente: `2026-08-06`
Fecha de análisis: `2026-08-07`
Estado: `abierto`
Severidad: `alta`

## Resumen

El sistema registró una alerta real de tipo `geofence_exit` para `Socio 24` a las `23:29:35` del `2026-08-06` y la marcó en la vista de eventos como `notified: 1`, pero el grupo operativo de Telegram no recibió ningún mensaje.

Durante el análisis del `2026-08-07`, se comprobó que:

- la regla sí decidió que había que notificar
- el bot de Telegram existe y responde
- el bot pertenece al grupo correcto
- un `sendMessage` manual de diagnóstico al mismo grupo funcionó correctamente

## Impacto

- Falsa sensación de entrega correcta en el panel y en la API `/events`
- Pérdida de confianza operativa en una alerta real
- Ausencia de trazabilidad forense sobre el resultado real del envío

## Evento afectado

- Dispositivo: `laser-azul`
- Nombre visible: `Socio 24`
- Tipo: `geofence_exit`
- Severidad: `high`
- Fecha/hora: `2026-08-06T23:29:35+02:00`
- Coordenadas: `40.0439949, 0.0641583`
- Estado registrado: `alerted`
- Razón registrada: `rule_matched`
- Campo expuesto por la API: `notified: 1`

## Evidencia verificada

### Estado del endpoint

El endpoint desplegado respondió correctamente:

- `GET /health` -> `{"status": "ok"}`
- `GET /dashboard/summary` -> sistema `ok`
- `GET /events` -> contiene el evento afectado

### Estado del grupo y bot de Telegram

Comprobaciones realizadas el `2026-08-07`:

- `getMe` del bot: correcto
- `getChat` sobre `-5114249038`: correcto
- `getChatMember` del bot en ese grupo: correcto, estado `member`
- `sendMessage` manual al grupo: correcto, respuesta `ok: true`

Resultado: el canal Telegram estaba funcional en el momento del análisis.

## Hallazgo principal

El sistema actual **no registra entrega real de notificación**.

El campo `notified` expuesto en `/events` no significa "Telegram entregado", sino "la decisión interna requería notificar".

Código relevante:

- [src/cvb_vigilance/storage.py](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/src/cvb_vigilance/storage.py:194)
- [src/cvb_vigilance/service.py](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/src/cvb_vigilance/service.py:39)
- [src/cvb_vigilance/notifiers.py](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/src/cvb_vigilance/notifiers.py:46)

Comportamiento actual:

1. Se evalúa la regla.
2. Se guarda la decisión con `should_notify = 1`.
3. Se intenta `sendMessage`.
4. Si Telegram falla, el error solo se imprime por stderr como `[notifier-error] ...`.
5. No se persiste en base ni el éxito ni el fallo del envío.

## Lo que sí sabemos

- La alerta fue considerada válida para avisar.
- El grupo configurado es `CVB Vigilantes`.
- El `chat_id` configurado responde correctamente.
- El `bot_token` configurado respondió correctamente durante el análisis.
- No parece un problema estructural de configuración fija del bot.

## Lo que no podemos demostrar a posteriori

No existe evidencia persistida que permita probar cuál fue la causa exacta del fallo histórico de entrega del `2026-08-06 23:29:35`.

Hipótesis plausibles:

- fallo transitorio de red saliente desde el contenedor
- error puntual de la API de Telegram
- reinicio o condición transitoria del proceso en el momento del envío

Hipótesis menos probables tras la verificación:

- `chat_id` erróneo
- bot ausente del grupo
- token inválido permanente

## Causa raíz conocida

Causa raíz de producto/observabilidad:

- el sistema modela `notified` como **intención de envío**, no como **entrega confirmada**

Esto impide distinguir entre:

- alerta enviada correctamente
- alerta fallida
- alerta no intentada por caída del notificador

## Riesgo adicional detectado

Durante el análisis se verificó que la API de Bunny permite leer variables de entorno del contenedor desde la configuración de la app, incluyendo secretos sensibles.

Esto implica que deben considerarse expuestos:

- `PAJ_API_PASSWORD`
- `TELEGRAM_BOT_TOKEN`
- cualquier otro secreto cargado como variable de entorno en el `Magic Container`

## Acciones correctivas recomendadas

### Inmediatas

- Rotar `PAJ_API_PASSWORD`
- Rotar `TELEGRAM_BOT_TOKEN`
- Revisar si Bunny conserva logs históricos de contenedor alrededor de `2026-08-06 23:29-23:30`

### De producto

- Añadir tabla de entregas por notificador
- Guardar por intento: `channel`, `status`, `error_detail`, `sent_at`
- Separar `should_notify` de `delivery_status`
- Mostrar en dashboard `sent`, `failed` o `partial`
- Marcar el sistema como `degradado` si falla Telegram en una alerta real

### De operación

- Añadir endpoint o acción interna de `test Telegram`
- Añadir alerta de salud si el bot falla en el último intento
- Definir procedimiento de comprobación tras cada redeploy

## Conclusión

El incidente no demuestra una mala configuración permanente de Telegram. Lo que demuestra con certeza es un defecto serio de observabilidad y auditoría en el sistema: una alerta puede figurar como "notificada" sin haber constancia real de entrega.

Hasta corregir esto, cualquier `notified: 1` debe interpretarse como:

> "el sistema quiso avisar"

y no como:

> "Telegram recibió el mensaje"

## Resolución (2026-08-07)

Estado: `corregido en producción`

Cambios aplicados (código):

- **Reintentos de envío**: cada canal se intenta hasta `notification_retries` veces
  (por defecto 3, con `notification_retry_delay_seconds` entre intentos). Un fallo
  transitorio como el del 2026-08-06 se habría reenviado con éxito.
- **Entrega real persistida**: nueva tabla `notification_deliveries` (por intento:
  `channel`, `status` sent/failed, `attempts`, `error_detail`, `created_at`).
- **`/events` distingue intención de entrega**: nuevo campo `delivery`
  (`sent` / `failed` / `pending` / `none`). El panel muestra **FALLÓ** en rojo, ya
  no un "sí" engañoso.
- **El sistema se marca `degradado`** si hay una alerta que debía notificar y NO se
  entregó por ningún canal (contador `failed_deliveries_today` + banner de aviso).
- **Test de canal bajo demanda**: `POST /dashboard/test-telegram` envía un mensaje
  de prueba y devuelve el resultado real por canal (verificación tras redeploy).

Pendiente de OPERACIÓN (acción del usuario, no de código):

- **Rotar `PAJ_API_PASSWORD` y `TELEGRAM_BOT_TOKEN`** (expuestos vía API de Bunny).
  Tras rotar, actualizar las variables de entorno del `Magic Container`.
