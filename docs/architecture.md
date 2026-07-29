# Arquitectura propuesta

## 1. Objetivo real

El problema no es "saber donde esta un barco", sino detectar un incidente en curso entre las 01:00 y las 07:00 con suficiente confianza como para movilizar voluntarios sin quemarlos con falsas alarmas.

Eso cambia varias decisiones:

- El GPS sirve como sensor de evento, no como sistema de recuperacion.
- El canal de alerta debe ser inmediato y auditable.
- El sistema debe priorizar baja tasa de falso positivo sobre cobertura maxima.
- Toda decision debe quedar registrada para revisar incidentes y ajustar reglas.

## 2. Cuestionamiento de la idea inicial

### Lo bueno

- Usar PAJ como sensor inicial permite arrancar rapido.
- Reaprovechar el correo como fuente de eventos evita depender de una app cerrada.
- Limitar el sistema a la madrugada reduce ruido operacional.

### Debilidades

1. El correo no es un canal de tiempo real garantizado.
Puede llegar con retraso de minutos o perderse por filtros, cuota o problemas IMAP.
Ahora que la cuenta del club tiene acceso API real, esta debilidad deja de ser necesaria en la v1.

2. Un GPS por si solo detecta mal el vandalismo "sin desplazamiento".
Si rompen, cortan, fuerzan o manipulan una embarcacion sin sacarla de la geovalla, el GPS puede no disparar nada util.

3. El concepto "barco abandona geovalla" puede llegar tarde.
Para cuando cruza la geovalla, el acto puede llevar ya tiempo en curso.

4. Cinco localizadores solo cubren una parte del riesgo.
Los actos vandálicos pueden desplazarse a otras embarcaciones o instalaciones.

5. Un grupo de mensajeria no garantiza despertar a nadie.
Telegram simplifica mucho la operativa de grupo, pero sigue dependiendo de la configuracion de notificaciones del movil.

## 3. Arquitectura recomendada

### Recomendacion ejecutiva

Para fase 1 recomiendo:

- Backend principal en Python.
- Despliegue en Bunny Magic Containers con recursos nuevos y aislados.
- Ingesta primaria por API oficial de PAJ.
- SQLite en Bunny para la v1; PostgreSQL cuando haya multi-sede, panel multiusuario o camaras.
- Notificaciones mediante adaptador desacoplado.
- Telegram como canal unico en la v1.
- Diseñar desde ya el sistema para anadir llamada telefonica automatica o SMS como escalado posterior.

### Flujo objetivo

```text
PAJ API / futuros sensores
    -> capa de ingesta
    -> normalizacion de eventos
    -> motor de reglas
    -> deduplicacion / correlacion / enfriamiento
    -> cola de alertas
    -> notificador primario y secundario
    -> voluntarios / policia
```

### Componentes

1. Capa de ingesta
- API oficial de PAJ con login por token y lectura de notificaciones.
- Futuro: webhooks de otros GPS, LoRa gateway, camaras IP, sensores.

2. Normalizador
- Convierte cada entrada a un esquema comun:
  - `source`
  - `device_id`
  - `device_name`
  - `alert_type`
  - `occurred_at`
  - `received_at`
  - `position`
  - `raw_payload`
  - `confidence`

3. Motor de reglas
- Ventana horaria 01:00-07:00.
- Reglas por dispositivo, tipo de alerta, repeticion y combinacion.
- Priorizacion por criticidad.

4. Correlacion y anti-ruido
- Deduplicacion por dispositivo y alerta.
- Cooldown de N minutos.
- Regla "dos eventos en X minutos" para alertas ruidosas.
- Lista blanca de eventos no accionables.

5. Salida de alertas
- Telegram primario en la v1.
- Futuro: backup por otro canal si no hay confirmacion.
- Formato corto y operacional.

6. Persistencia y auditoria
- Base de datos de eventos, decisiones, alertas emitidas y ACK.
- Panel minimo o logs consultables.

## 4. Comparativa de tecnologias

### Python

Ventajas:
- Muy bueno para parsing de email, reglas, integracion IMAP, APIs y ML futuro.
- Ecosistema solido para camaras, vision e IA.
- Rapido para una v1 limpia y mantenible.

Inconvenientes:
- Menos comodo que n8n para flujos visuales.
- Necesita algo de disciplina de despliegue y observabilidad.

Veredicto:
- Opcion recomendada para el backend central.

### Node.js

Ventajas:
- Buen encaje para webhooks y APIs.
- Ecosistema fuerte en automatizacion.

Inconvenientes:
- Para procesamiento futuro de vision e integraciones heterogeneas, Python encaja mejor.
- Si el motor de reglas crece con analitica e IA, Python gana traccion.

Veredicto:
- Valido, pero no mi primera opcion aqui.

### n8n

Ventajas:
- Excelente para prototipar rapido API polling -> reglas simples -> notificacion.
- Muy util como herramienta auxiliar de integracion.

Inconvenientes:
- Cuando aparecen correlacion, dedupe serio, historico y reglas complejas, se vuelve fragil.
- Menor control sobre testing y versionado de logica critica.

Veredicto:
- Bueno como pegamento periferico, no como cerebro central.

### Home Assistant

Ventajas:
- Bueno para sensores y automatizaciones domesticas.
- Integra bien hardware y eventos locales.

Inconvenientes:
- El problema principal aqui es de backend de eventos y respuesta operativa, no domotica.
- Puede acabar forzando un modelo que no es el ideal para multi-sede y productos de terceros.

Veredicto:
- No lo pondria como nucleo del sistema.

### Make

Ventajas:
- Rapido para pruebas de concepto.

Inconvenientes:
- Coste recurrente, menor control, dependencia externa y peor trazabilidad tecnica.

Veredicto:
- No recomendable como base de un sistema de seguridad.

### Cloudflare Workers

Ventajas:
- Muy buena disponibilidad, despliegue simple, webhook rapido.

Inconvenientes:
- Polling con estado y persistencia es mas comodo en un backend clasico.
- Logica con almacenamiento y polling es mas comoda en un backend clasico.

Veredicto:
- Util para piezas concretas, no como base si el origen es email.

### VPS

Ventajas:
- Control, coste bajo, IP estable, facil integrar IMAP y procesos persistentes.

Inconvenientes:
- Requiere mantenimiento minimo.

Veredicto:
- Mejor punto de partida.

### Bunny Magic Containers

Ventajas:
- Encaja bien para desplegar una API Python pequena y aislada.
- Permite separar este proyecto de otros recursos ya existentes si se crean contenedores nuevos.
- Es suficiente para una v1 con una sola region y una sola instancia.

Inconvenientes:
- Si la app escala horizontalmente, SQLite deja de ser una buena base.
- Hay que controlar bien que no aparezcan varias instancias escribiendo a la vez.

Veredicto:
- Muy razonable para la v1 si se mantiene topologia simple.

### Raspberry Pi

Ventajas:
- Barata y suficiente tecnicamente.

Inconvenientes:
- Si no hay electricidad local, no resuelve nada in situ.
- En playa y entorno hostil, anades otro punto de fallo fisico.
- Si se cae la conectividad o el equipo, pierdes el cerebro.

Veredicto:
- No la usaria como backend principal.

## 5. API PAJ + canal de alerta para la v1

La cuenta del club ya ha demostrado acceso API util:

- login por `POST /api/v1/login`
- lectura de `GET /api/v1/notifications`

Eso cambia la recomendacion de fase 1:

- usar API PAJ como fuente principal
- dejar Gmail solo como fallback o para comparacion de latencia si algun dia interesa
- alojar la app en Bunny Magic Containers con SQLite local como decision provisional de v1

## Telegram

Ventajas:
- Muy simple para grupos y bots.
- API HTTP directa y facil de automatizar.
- Permite sacar una v1 operativa sin depender de integraciones mas pesadas.

Inconvenientes:
- Si el usuario tiene Telegram silenciado, no hay garantia de que la alerta suene.
- No sustituye una politica real de ACK y escalado.

Recomendacion:
- Usarlo como canal unico en la v1.
- Mantener los mensajes muy cortos y accionables.
- Preparar desde ya el modelo de confirmacion aunque la v1 aun no lo automatice.

## Alternativas para fases posteriores

- Llamada automatica: la mejor opcion para criticidad alta.
- SMS: respaldo simple.
- WhatsApp: opcional si mas adelante necesitais redundancia o un segundo canal.

### Recomendacion operativa

No diseñaria el sistema alrededor de "un grupo de Telegram". Lo diseñaria alrededor de "notificar con confirmacion a una guardia".

Eso cambia el modelo futuro:

- Telegram como aviso visible.
- ACK de voluntarios.
- Si nadie responde en 2 minutos, escalar.
- Si dos responden, congelar nuevas notificaciones.

## 6. Reglas iniciales recomendadas

1. `geofence_exit` en embarcacion sensible entre 01:00 y 07:00
- Alertar inmediatamente.

2. `movement` o `vibration`
- No alertar a la primera.
- Exigir 2 eventos en 10 minutos o confirmacion por segundo sensor.

3. `low_battery`
- No movilizar voluntarios.
- Crear incidencia de mantenimiento.

4. `gps_offline`
- No movilizar automaticamente, pero marcar riesgo de ceguera.

## 7. Escalabilidad futura

Para soportar camaras, IA y multi-club, la clave es no acoplarse a PAJ ni a un formato concreto de proveedor.

### Modelo evolutivo

- Hoy: API PAJ.
- Manana: webhook GPS de otros fabricantes.
- Despues: sensores LoRa y vibracion.
- Luego: camaras IP con verificacion IA.

La interfaz estable debe ser el evento normalizado, no el formato de PAJ.

## 8. Puntos debiles que debes asumir desde ya

1. Sin energia local no podras poner camaras o sensores activos de forma trivial.
Necesitaras bateria, solar, o puntos remotos con autonomia real y mantenimiento.

2. El GPS no cubre vandalismo estatico.
Romper velas, cabos o herrajes puede no mover el barco.

3. La respuesta humana debe tener protocolo.
Si no hay guardias, turnos, ACK y criterios de escalado, el software solo mueve el problema.

4. Debes decidir quien asume responsabilidad ante una falsa alarma o una no deteccion.

## 9. Preguntas que faltan

1. ¿Que tipo exacto de vandalismo queréis detectar primero?
No es lo mismo robo de motor, sabotaje, destrozo, intrusión o arrastre.

2. ¿Los PAJ emiten solo geovalla o tambien movimiento, golpe, retirada de bateria o desconexion?

3. ¿Que latencia real tiene la API de notificaciones respecto al evento original?
Necesitas medirla durante varios dias, no asumirla.

4. ¿Teneis dominio propio para un correo dedicado y reenvio controlado?

5. ¿Necesitais evidencias para la Policia Local?
Si la respuesta es si, el sistema debe guardar trazas, hora, mensaje y posicion.

6. ¿Quien confirma la alerta y quien cierra el incidente?

7. ¿Cuanto tiempo podeis tolerar sin servicio si cae Telegram, el VPS o el correo?

8. ¿Quereis cubrir solo embarcaciones o tambien caseta, remolques, motores, grua y accesos?

9. ¿Hay cobertura movil estable de madrugada exactamente en la playa donde estan los barcos?

10. ¿Quereis una solucion "club unico" o un producto replicable para varios clubes?

## 10. Decision recomendada

Si el objetivo es arrancar bien sin sobredisenar:

- Backend en Python sobre Bunny Magic Containers.
- Acceso API oficial de PAJ.
- Motor de reglas propio.
- SQLite en Bunny al principio.
- Telegram como canal unico para la v1.
- Punto de integracion listo para llamada o SMS en una fase posterior.
- Diseñar desde el principio un esquema comun de eventos para crecer a camaras y sensores.
