variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "outfit"
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "gcp_project" {
  description = "GCP project id. Needs a linked billing account for Cloud Run and Cloud Build."
  type        = string
}

variable "gcp_region" {
  type    = string
  default = "us-central1"
}

variable "gemini_api_key" {
  description = "Gemini API key from AI Studio."
  type        = string
  sensitive   = true
}

variable "demo_key" {
  description = "Value of the x-demo-key header for /score and /status. It ships in the page. Generated when null."
  type        = string
  default     = null
  sensitive   = true
}

variable "admin_key" {
  description = "Value of the x-admin-key header for /warm and /sleep. Never ships in the page. Generated when null."
  type        = string
  default     = null
  sensitive   = true
}

variable "enable_gpu" {
  description = "Create the SageMaker endpoint. false brings up only the front door and the Google side."
  type        = bool
  default     = true
}

variable "decider_url" {
  description = "Decider base URL the front door calls when enable_gpu is false."
  type        = string
  default     = ""
}

variable "decider_image_tag" {
  description = "Tag of the decider image in the ECR repo. make up sets it."
  type        = string
  default     = "latest"
}

variable "decider_model" {
  type    = string
  default = "StrandsAgents/strands-decider-E2B-gemma4-v2-2611"
}

variable "instance_type" {
  type    = string
  default = "ml.g6.xlarge"
}

variable "decider_memory_mb" {
  description = "Memory SageMaker reserves for one decider copy when it places it. A reservation, not a cap on the container: the pool it comes from is far smaller than the instance, and a 16 GiB one refused 4096 (docs/unknowns.md, C17)."
  type        = number
  default     = 128
}

variable "frontdoor_concurrency" {
  description = "Reserved concurrency for the front door Lambda. -1 removes the cap (needed on accounts whose concurrency limit is 10)."
  type        = number
  default     = 4
}

variable "stylist_image" {
  description = "Full stylist image URI. make up sets it; the default is Google's sample so a plan works before the first build."
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "stylist_model" {
  description = "Gemini model the stylist asks. On a free-tier key only the flash-lite models answered (docs/unknowns.md, G7)."
  type        = string
  default     = "gemini-3.5-flash-lite"
}

variable "stylist_fallback_models" {
  description = "Asked in turn when the model before gives no advice within its share of the stylist's time limit. gemini-flash-lite-latest is the same model as stylist_model, and gemini-3.1-flash-lite is the only other lite model that answered on a free-tier key."
  type        = list(string)
  default     = ["gemini-3.1-flash-lite"]
}

variable "hosting_site_id" {
  description = "Firebase Hosting site id, globally unique. Defaults to <name>-<random hex>, new after each make down."
  type        = string
  default     = null
}

variable "log_retention_days" {
  type    = number
  default = 7
}

variable "enable_cloud_builder" {
  description = "Create the CodeBuild project and IAM role for make decider-image-cloud."
  type        = bool
  default     = false
}

variable "repo_url" {
  description = "Where CodeBuild fetches the commit for make decider-image-cloud. Public, so no credential."
  type        = string
  default     = "https://github.com/wakeupmh/system1-outfit-checker.git"
}
