output "app_id" {
  description = "ID de la aplicacion Magic Container. Guardalo como variable APP_ID en GitHub Actions."
  value       = bunnynet_compute_container_app.cvb.id
}

output "image_registry_id" {
  description = "ID del registro GHCR creado en Bunny."
  value       = bunnynet_compute_container_imageregistry.ghcr.id
}
