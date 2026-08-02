terraform {
  required_version = ">= 1.5"
  required_providers {
    bunnynet = {
      source = "BunnyWay/bunnynet"
    }
  }
}

provider "bunnynet" {
  # Se lee de la variable de entorno BUNNYNET_API_KEY o de TF_VAR_bunny_api_key.
  api_key = var.bunny_api_key
}

# Registro privado GHCR para que Bunny pueda tirar de la imagen publicada por CI.
resource "bunnynet_compute_container_imageregistry" "ghcr" {
  registry = "GitHub"
  username = var.ghcr_username
  token    = var.ghcr_token
}

# Aplicacion Magic Container: una sola instancia, una sola region UE (SQLite -> sin escritores concurrentes).
resource "bunnynet_compute_container_app" "cvb" {
  name = var.app_name

  # Instancia unica: imprescindible con SQLite en volumen local.
  autoscaling_min     = 1
  autoscaling_max     = 1
  regions_required    = [var.region]
  regions_allowed     = [var.region]
  regions_max_allowed = 1

  container {
    name            = "app"
    image_registry  = bunnynet_compute_container_imageregistry.ghcr.id
    image_namespace = var.image_namespace
    image_name      = var.image_name
    image_tag       = var.image_tag

    endpoint {
      name = "app"
      type = "CDN"

      cdn {
        origin_ssl = false
      }

      port {
        container = 8080
        protocols = ["TCP"]
      }
    }

    # Volumen persistente para la base de datos SQLite.
    volumemount {
      name = "data"
      path = "/data"
    }

    # --- Configuracion de la app (no secreta) ---
    env {
      name  = "CVB_CONFIG_PATH"
      value = "/app/config/system.bunny.json"
    }
    env {
      name  = "CVB_CONFIG_TEMPLATE_PATH"
      value = "/app/config/system.bunny.json.example"
    }
    env {
      name  = "CVB_DB_PATH"
      value = "/data/cvb-vigilancia/data.sqlite3"
    }
    env {
      name  = "CVB_SYNC_INTERVAL_SECONDS"
      value = tostring(var.sync_interval_seconds)
    }
    env {
      name  = "CVB_HOST"
      value = "0.0.0.0"
    }
    env {
      name  = "CVB_PORT"
      value = "8080"
    }

    # --- Secretos (PAJ / Telegram) ---
    env {
      name  = "PAJ_API_EMAIL"
      value = var.paj_api_email
    }
    env {
      name  = "PAJ_API_PASSWORD"
      value = var.paj_api_password
    }
    env {
      name  = "TELEGRAM_BOT_TOKEN"
      value = var.telegram_bot_token
    }
    env {
      name  = "TELEGRAM_CHAT_ID"
      value = var.telegram_chat_id
    }
  }

  volume {
    name = "data"
    size = var.volume_size_gb
  }

  lifecycle {
    # El tag de imagen lo gestiona el despliegue continuo (GitHub Actions),
    # asi que Terraform no debe intentar revertirlo en futuras ejecuciones.
    ignore_changes = [
      container[0].image_tag,
      container[0].image_digest,
    ]
  }
}
