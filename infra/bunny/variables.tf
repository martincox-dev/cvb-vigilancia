variable "bunny_api_key" {
  description = "Bunny API key. Se pasa via TF_VAR_bunny_api_key (secret de GitHub Actions). Nunca en el repo."
  type        = string
  sensitive   = true
}

variable "app_name" {
  description = "Nombre del Magic Container nuevo (no reutilizar recursos existentes de IMK)."
  type        = string
  default     = "cvb-vigilancia-api"
}

variable "region" {
  description = "Region unica europea (codigo Bunny). DE = Frankfurt."
  type        = string
  default     = "DE"
}

# --- Imagen (GHCR: ghcr.io/<namespace>/<name>) ---
variable "image_namespace" {
  description = "Namespace de la imagen en GHCR (usuario/org de GitHub)."
  type        = string
  default     = "martincox-dev"
}

variable "image_name" {
  description = "Nombre de la imagen en GHCR."
  type        = string
  default     = "cvb-vigilancia"
}

variable "image_tag" {
  description = "Tag inicial. El despliegue continuo lo sobreescribe con el sha del commit."
  type        = string
  default     = "latest"
}

variable "ghcr_username" {
  description = "Usuario de GitHub para autenticarse contra GHCR."
  type        = string
}

variable "ghcr_token" {
  description = "Token de GitHub con permiso read:packages para que Bunny pueda descargar la imagen."
  type        = string
  sensitive   = true
}

# --- Recursos ---
variable "volume_size_gb" {
  description = "Tamano del volumen persistente para SQLite, en GB."
  type        = number
  default     = 2
}

variable "sync_interval_seconds" {
  description = "Cadencia del bucle de sincronizacion PAJ."
  type        = number
  default     = 60
}

# --- Secretos de la aplicacion ---
variable "paj_api_email" {
  type      = string
  sensitive = true
}

variable "paj_api_password" {
  type      = string
  sensitive = true
}

variable "telegram_bot_token" {
  type      = string
  sensitive = true
}

variable "telegram_chat_id" {
  type = string
}
