# Bunny deployment

## Despliegue automatico desde el movil (CI/CD)

Objetivo: no tocar nunca el panel de Bunny. Todo se dispara desde GitHub.

```
Tu (movil) -> me pides un cambio -> push a main
                                       |
                        GitHub Actions construye la imagen -> GHCR
                                       |
                        Llama a la API de Bunny -> el contenedor se actualiza solo
```

### Configuracion inicial (una sola vez)

Todo se hace desde la web/app de GitHub (funciona en el movil):

1. **Anadir secrets** en `Settings -> Secrets and variables -> Actions`:
   - `BUNNYNET_API_KEY` (mejor una key de alcance limitado, no la Global de la cuenta)
   - `GHCR_PULL_TOKEN` (PAT de GitHub con permiso `read:packages`)
   - `PAJ_API_EMAIL`, `PAJ_API_PASSWORD`
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
2. **Publicar al menos una imagen**: haz un push a `main` (o lanza el workflow
   `Publish Container Image` a mano). Asi la imagen existe en GHCR.
3. **Crear el contenedor por API**: en la pestana `Actions`, lanza el workflow
   `Bunny Setup (crear contenedor)` y escribe `CREAR` para confirmar.
   Usa Terraform ([infra/bunny](../infra/bunny)) con el provider oficial
   `BunnyWay/bunnynet` para crear el Magic Container, el volumen y el endpoint.
4. **Guardar el APP_ID**: al terminar, el resumen del workflow muestra el `APP_ID`.
   Guardalo como **variable** de repositorio `APP_ID` en
   `Settings -> Secrets and variables -> Actions -> Variables`.

### Dia a dia

A partir de ahi, **cada push a `main` despliega solo**: el workflow
`Publish Container Image` construye la imagen, la sube a GHCR y ejecuta el paso
`Deploy to Bunny Magic Containers` (accion oficial `BunnyWay/actions/container-update-image`)
que actualiza el contenedor al nuevo tag. Tu unico trabajo es pedir el cambio.

### Notas

- El workflow de despliegue se salta el paso de deploy si `APP_ID` aun no existe,
  asi que no falla antes de completar el setup.
- `Bunny Setup` usa estado local (no persistente) y guarda `terraform.tfstate`
  como artifact. Esta pensado para la creacion inicial; no lo relances a la ligera.
- Ningun secreto se guarda en el repo: van como secrets de GitHub Actions.

## Criterio de seguridad y alcance

- No reutilizar ni modificar recursos existentes de IMK.
- Crear recursos nuevos para este proyecto: `Magic Container`, `Database` y, si hiciera falta, `Storage`.
- No guardar la Global API Key de Bunny en archivos versionados.
- Usar variables de entorno o secretos del proveedor.

## Topologia recomendada

### v1

- 1 `Magic Container` nuevo en region UE.
- 1 `Magic Container` nuevo con `SQLite` local como unica base de datos de la v1.
- 0 CDN necesario para la API.
- 0 Storage necesario en v1 salvo que luego guardemos imagenes o evidencias.

## Nombres sugeridos de recursos nuevos

- `cvb-vigilancia-api`
- `cvb-vigilancia-artifacts` solo si mas adelante hace falta almacenamiento de ficheros

## Variables de entorno

No persistas secretos en el repo.

- `PAJ_API_EMAIL`
- `PAJ_API_PASSWORD`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `BUNNY_API_KEY`
- `CVB_CONFIG_PATH`
- `CVB_DB_PATH`
- `CVB_SYNC_INTERVAL_SECONDS`

## Despliegue recomendado

1. Crear un `Magic Container` nuevo para la app Python.
2. Elegir una sola region europea.
3. Desactivar cualquier autoscaling horizontal o multi-region para no introducir escritores concurrentes sobre SQLite.
4. Montar un volumen nuevo y exclusivo para este proyecto.
5. Guardar `data.sqlite3` en ese volumen persistente.
6. Configurar variables de entorno en Bunny, no en `config/system.json`.
7. Programar un cron externo o interno para ejecutar la sincronizacion de PAJ cada 30-60 segundos.

## Imagen y arranque

- La imagen usa [Dockerfile](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/Dockerfile).
- El entrypoint es [scripts/entrypoint.sh](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/scripts/entrypoint.sh).
- El workflow [publish-image.yml](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/.github/workflows/publish-image.yml) publica la imagen a `ghcr.io/martincox-dev/cvb-vigilancia`.
- El entrypoint hace dos cosas:
  - arranca la API en el puerto `8080`
  - lanza un bucle de sincronizacion PAJ cada `CVB_SYNC_INTERVAL_SECONDS`
  - si falta el fichero de config final, lo crea desde una plantilla

## Decision oficial para la v1

La v1 funcionara con:

- `Python app` en un `Magic Container` nuevo
- `SQLite` local persistido en volumen nuevo
- `Telegram` como unico canal de salida

No se creara por ahora una `Bunny Database` separada.

## Por que no tocar nada existente

Magic Containers y volúmenes persistentes pueden inducir estados laterales si se reaprovechan recursos compartidos.
Para un sistema de vigilancia conviene separar completamente:

- logs
- base de datos
- secretos
- lifecycle del despliegue

## Recomendacion de base de datos

### Piloto corto

- SQLite local persistido en volumen del propio Magic Container.
- Valido mientras haya una sola instancia y una sola region.

### Sistema operativo real

- Base de datos nueva y separada del contenedor.
- Preferencia: PostgreSQL gestionado.
- `Bunny Database` es aceptable si encaja con vuestro flujo, pero validaria antes sus limites para escritura, auditoria y evolucion futura.

## Limites aceptados en esta decision

- No alta disponibilidad real de base de datos.
- No escalado horizontal del backend.
- No varios workers escribiendo a la vez.
- Migracion futura previsible a PostgreSQL si el sistema crece.

## Checklist de despliegue v1

1. Crear un `Magic Container` nuevo solo para `cvb-vigilancia-api`.
2. Crear un volumen persistente nuevo solo para este proyecto.
3. Montar el volumen en una ruta fija para la SQLite.
4. Copiar `config/system.example.json` a `config/system.json` localmente antes de construir o montar una configuracion equivalente.
   Mejor base recomendada: `config/system.bunny.json.example`.
5. Configurar `PAJ_API_EMAIL`, `PAJ_API_PASSWORD`, `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`.
6. Configurar `CVB_DB_PATH` a una ruta dentro del volumen persistente.
7. Configurar `CVB_SYNC_INTERVAL_SECONDS` segun la cadencia deseada.
8. Desplegar una sola instancia en una sola region UE.
9. Ejecutar una primera sincronizacion manual de PAJ.
10. Verificar que Telegram recibe alertas reales.
11. Activar polling programado o dejar el bucle interno activo.

## Siguiente paso practico

Antes de crear la app en Bunny, deja que GitHub Actions publique al menos una imagen en GHCR.
Con eso, el contenedor de Bunny puede apuntar a:

- `ghcr.io/martincox-dev/cvb-vigilancia:latest`

o a una etiqueta concreta de commit si prefieres despliegues mas controlados.

## Valores recomendados para Bunny v1

- `CVB_CONFIG_PATH=/app/config/system.bunny.json`
- `CVB_DB_PATH=/data/cvb-vigilancia/data.sqlite3`
- `CVB_SYNC_INTERVAL_SECONDS=60`
- `CVB_HOST=0.0.0.0`
- `CVB_PORT=8080`
- `CVB_CONFIG_TEMPLATE_PATH=/app/config/system.bunny.json.example`

## Fichero de configuracion recomendado

Usa como punto de partida:

- [config/system.bunny.json.example](/Users/martincox/Documents/IMK%20Web%20varios/CVB%20Vigilancia/config/system.bunny.json.example)

Ajusta antes de desplegar:

- `devices[].paj_device_ids`
- nombres reales de embarcaciones
- tipos de alerta que finalmente useis
- `disable_notification` si quereis pruebas silenciosas al principio
