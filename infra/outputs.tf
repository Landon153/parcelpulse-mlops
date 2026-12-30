output "image" {
  value = local.image
}

output "inbox" {
  value = google_storage_bucket.files["inbox"].url
}

output "outbox" {
  value = google_storage_bucket.files["outbox"].url
}

output "service_url" {
  value = one(google_cloud_run_v2_service.api[*].uri)
}
