output "artifact_registry_repository" {
  value = google_artifact_registry_repository.evalgate.name
}

output "workload_identity_provider" {
  value = google_iam_workload_identity_pool_provider.github.name
}

output "deploy_service_account" {
  value = google_service_account.deploy.email
}

output "api_service_uri" {
  value = google_cloud_run_v2_service.api.uri
}
