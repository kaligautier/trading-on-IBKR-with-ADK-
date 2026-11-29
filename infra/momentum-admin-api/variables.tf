variable "project_id" {
  type        = string
  description = "Existing GCP project with Cloud Run, Secret Manager and registry enabled."
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project_id))
    error_message = "Use a GCP project ID, not its display name or number."
  }
}
variable "region" {
  type    = string
  default = "europe-west1"
}
variable "image" {
  type        = string
  description = "Immutable admin API image in the existing market-scanner registry."
  validation {
    condition     = can(regex("^${var.region}-docker\\.pkg\\.dev/${var.project_id}/market-scanner/momentum-admin-api@sha256:[0-9a-f]{64}$", var.image))
    error_message = "Use an immutable momentum-admin-api image digest in this project."
  }
}
variable "database_secret_version" {
  type        = string
  description = "momentum_suggestions_admin URL with sslmode=verify-full&sslrootcert=/etc/database/ca.pem."
  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.database_secret_version))
    error_message = "Pin a numeric secret version."
  }
}
variable "ca_secret_id" {
  type        = string
  default     = "momentum-database-ca"
  description = "Existing CA secret, managed by infra/momentum-api."
}
variable "ca_secret_version" {
  type = string
  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.ca_secret_version))
    error_message = "Pin a numeric CA secret version."
  }
}
variable "invoker_members" {
  type        = set(string)
  description = "Operators allowed to review suggestions. Each must be a user, so the API can record who reviewed."
  validation {
    condition     = length(var.invoker_members) > 0 && alltrue([for member in var.invoker_members : can(regex("^user:[^ ]+@[^ ]+$", member))])
    error_message = "List at least one explicit user:email operator; no groups, service accounts or public members."
  }
}
