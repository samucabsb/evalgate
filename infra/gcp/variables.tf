variable "project_id" {
  description = "GCP project ID hosting EvalGate."
  type        = string
}

variable "region" {
  description = "GCP region for Artifact Registry and Cloud Run."
  type        = string
  default     = "southamerica-east1"
}

variable "github_repository" {
  description = "GitHub repository allowed to assume the deploy Service Account via OIDC."
  type        = string
  default     = "samucabsb/evalgate"
}

variable "environment" {
  description = "Deployment environment label (staging or production)."
  type        = string
  default     = "staging"
}

variable "bootstrap_image" {
  description = "Immutable image URI@sha256 used when creating Cloud Run resources."
  type        = string
}
