resource "google_cloud_run_v2_service" "api" {
  count               = local.deploy ? 1 : 0
  name                = "parcelpulse-api"
  location            = var.region
  deletion_protection = false

  template {
    service_account = google_service_account.identity["api"].email
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = "${local.image}@${var.image_digest}"
      resources {
        limits = { cpu = "1", memory = "1Gi" }
      }
      startup_probe {
        period_seconds    = 5
        failure_threshold = 12
        http_get {
          path = "/healthz"
          port = 8080
        }
      }
    }
  }
  depends_on = [google_artifact_registry_repository.images]
}

resource "google_cloud_run_v2_service_iam_member" "caller" {
  for_each = local.deploy ? var.api_invokers : toset([])
  name     = google_cloud_run_v2_service.api[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = each.key
}

resource "google_cloud_run_v2_job" "batch" {
  count               = local.deploy ? 1 : 0
  name                = "parcelpulse-batch"
  location            = var.region
  deletion_protection = false
  template {
    task_count = 1
    template {
      service_account = google_service_account.identity["batch"].email
      max_retries     = 2
      timeout         = "600s"
      containers {
        image   = "${local.image}@${var.image_digest}"
        command = ["python", "-m", "parcelpulse"]
        args = [
          "cloud-batch",
          "--inbox", google_storage_bucket.files["inbox"].name,
          "--outbox", google_storage_bucket.files["outbox"].name
        ]
        resources {
          limits = { cpu = "1", memory = "1Gi" }
        }
      }
    }
  }
  depends_on = [google_storage_bucket_iam_member.read, google_storage_bucket_iam_member.write]
}

resource "google_cloud_run_v2_job_iam_member" "timer" {
  count    = local.deploy && var.schedule_enabled ? 1 : 0
  name     = google_cloud_run_v2_job.batch[0].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.identity["timer"].email}"
}

resource "google_cloud_scheduler_job" "daily" {
  count     = local.deploy && var.schedule_enabled ? 1 : 0
  name      = "parcelpulse-daily"
  region    = var.region
  schedule  = "0 6 * * *"
  time_zone = "Asia/Ho_Chi_Minh"
  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.batch[0].id}:run"
    oauth_token {
      service_account_email = google_service_account.identity["timer"].email
    }
  }
  depends_on = [google_cloud_run_v2_job_iam_member.timer]
}
