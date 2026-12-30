locals {
  services = toset([
    "artifactregistry.googleapis.com",
    "cloudscheduler.googleapis.com",
    "iam.googleapis.com",
    "run.googleapis.com",
    "storage.googleapis.com"
  ])
  image  = "${var.region}-docker.pkg.dev/${var.project_id}/parcelpulse/scorer"
  deploy = var.image_digest != null
}

resource "google_project_service" "api" {
  for_each           = local.services
  service            = each.key
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "parcelpulse"
  location      = var.region
  format        = "DOCKER"
  depends_on    = [google_project_service.api]
}

resource "google_storage_bucket" "files" {
  for_each                    = toset(["inbox", "outbox"])
  name                        = "${var.project_id}-parcelpulse-${each.key}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      days_since_noncurrent_time = 30
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.api]
}

resource "google_service_account" "identity" {
  for_each   = toset(["api", "batch", "timer"])
  account_id = "parcelpulse-${each.key}"
  depends_on = [google_project_service.api]
}

resource "google_storage_bucket_iam_member" "read" {
  bucket = google_storage_bucket.files["inbox"].name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.identity["batch"].email}"
}

resource "google_storage_bucket_iam_member" "write" {
  bucket = google_storage_bucket.files["outbox"].name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.identity["batch"].email}"
}
