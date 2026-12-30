variable "project_id" {
  type        = string
  description = "Existing billing-enabled GCP project"
}

variable "region" {
  type    = string
  default = "asia-southeast1"
}

variable "image_digest" {
  type        = string
  default     = null
  nullable    = true
  description = "Set after pushing the release image. Leave null to bootstrap storage and the registry."
  validation {
    condition     = var.image_digest == null ? true : can(regex("^sha256:[a-f0-9]{64}$", var.image_digest))
    error_message = "Supply the immutable sha256 digest, including its prefix."
  }
}

variable "schedule_enabled" {
  type        = bool
  default     = false
  description = "Enable daily batch scoring after uploading dispatch.jsonl"
}

variable "api_invokers" {
  type        = set(string)
  default     = []
  description = "Named service accounts and users allowed to invoke the API"
  validation {
    condition     = alltrue([for member in var.api_invokers : can(regex("^(serviceAccount|user):[^@ ]+@[^@ ]+$", member))])
    error_message = "Use user:email or serviceAccount:email members."
  }
}
