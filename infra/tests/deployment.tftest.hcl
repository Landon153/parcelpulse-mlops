mock_provider "google" {}

variables {
  project_id = "parcelpulse-demo"
}

run "bootstrap" {
  command = plan
  assert {
    condition     = length(google_cloud_run_v2_service.api) == 0 && length(google_cloud_run_v2_job.batch) == 0 && length(google_cloud_scheduler_job.daily) == 0
    error_message = "Bootstrap must work before the first image exists."
  }
  assert {
    condition     = alltrue([for b in google_storage_bucket.files : b.public_access_prevention == "enforced" && b.versioning[0].enabled && !b.force_destroy])
    error_message = "Keep historical input and output generations private."
  }
}

run "release" {
  command = plan
  variables {
    image_digest = "sha256:${sha256("one")}"
  }
  assert {
    condition     = google_cloud_run_v2_service.api[0].template[0].containers[0].image == google_cloud_run_v2_job.batch[0].template[0].template[0].containers[0].image && length(google_cloud_scheduler_job.daily) == 0 && length(google_cloud_run_v2_service_iam_member.caller) == 0
    error_message = "Deploy the same release on both paths with scheduling and grants off by default."
  }
}

run "scheduled" {
  command = plan
  variables {
    image_digest     = "sha256:${sha256("two")}"
    schedule_enabled = true
    api_invokers     = ["user:operator@example.com"]
  }
  assert {
    condition     = length(google_cloud_scheduler_job.daily) == 1 && length(google_cloud_run_v2_job_iam_member.timer) == 1 && length(google_cloud_run_v2_service_iam_member.caller) == 1
    error_message = "Wire the timer and named caller to their corresponding targets."
  }
}

run "reject_mutable_tag" {
  command = plan
  variables {
    image_digest = "latest"
  }
  expect_failures = [var.image_digest]
}

run "reject_public_grant" {
  command = plan
  variables {
    api_invokers = ["allUsers"]
  }
  expect_failures = [var.api_invokers]
}
