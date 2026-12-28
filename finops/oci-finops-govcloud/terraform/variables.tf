variable "region" {
  description = "Tenancy HOME region. Cost reports, the Usage API and IAM all live there."
  type        = string
  validation {
    condition     = contains(["us-langley-1", "us-luke-1", "us-gov-ashburn-1", "us-gov-chicago-1", "us-gov-phoenix-1"], var.region)
    error_message = "Must be an OC2 region (us-langley-1, us-luke-1) or OC3 region (us-gov-ashburn-1, us-gov-chicago-1, us-gov-phoenix-1)."
  }
}

variable "tenancy_ocid" {
  type = string
}

variable "compartment_ocid" {
  description = "Compartment that holds everything this stack creates."
  type        = string
}

variable "tenancy_name" {
  description = "Shown in the per-tenancy widgets."
  type        = string
  default     = ""
}

variable "name_prefix" {
  type    = string
  default = "finops"
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,14}$", var.name_prefix))
    error_message = "2-15 lowercase letters and digits, starting with a letter."
  }
}

variable "cost_source" {
  description = "focus, cost_csv or usage_api. scripts/preflight.py prints the right one for your tenancy."
  type        = string
  validation {
    condition     = contains(["focus", "cost_csv", "usage_api"], var.cost_source)
    error_message = "Must be focus, cost_csv or usage_api."
  }
}

variable "usage_report_tenancy_ocid" {
  description = "Oracle's usage-report tenancy in your own realm. Required for focus and cost_csv, and never defaulted: the README lists documented candidates, which are unproven for cost reports."
  type        = string
  default     = ""
}

variable "report_namespace" {
  description = "Object Storage namespace holding Oracle's cost reports. Documented as bling for commercial; confirm yours with preflight."
  type        = string
  default     = "bling"
}

variable "lookback_days" {
  description = "How far back each run looks. Raise it for the first run to backfill, then lower it."
  type        = number
  default     = 7
}

variable "function_image" {
  description = "Image printed by scripts/build_push.sh. Leave empty on the first apply, which creates the registry repo."
  type        = string
  default     = ""
}

variable "schedule_enabled" {
  description = "Use OCI Resource Scheduler. Set to false if preflight could not reach it, and run scripts/invoke.sh from cron."
  type        = bool
  default     = true
}

variable "schedule_cron" {
  description = "UTC."
  type        = string
  default     = "15 11 * * *"
}

variable "subnet_ocid" {
  description = "Existing private subnet with a service gateway route. Empty creates a dedicated VCN."
  type        = string
  default     = ""
}

variable "vcn_cidr" {
  type    = string
  default = "10.90.0.0/24"
}

variable "kms_key_ocid" {
  description = "Vault key for the bucket and stream. Empty uses Oracle-managed keys."
  type        = string
  default     = ""
}

variable "kms_key_compartment_ocid" {
  description = "Compartment of kms_key_ocid. Defaults to compartment_ocid."
  type        = string
  default     = ""
}

variable "import_content" {
  description = "Import the FOCUS_OCI parser/source and the dashboard."
  type        = bool
  default     = true
}

variable "alert_emails" {
  description = "Notified on failed runs, missing runs and budget alerts. SMS is not available in OC2/OC3."
  type        = list(string)
  default     = []
}

variable "monthly_budget_usd" {
  description = "Optional tenancy-wide monthly budget. 0 creates none."
  type        = number
  default     = 0
}

variable "log_retention_days" {
  description = "Function and bucket access logs. OCI Logging accepts 30-180 in steps of 30."
  type        = number
  default     = 90
  validation {
    condition     = contains([30, 60, 90, 120, 150, 180], var.log_retention_days)
    error_message = "Must be 30, 60, 90, 120, 150 or 180."
  }
}

variable "freeform_tags" {
  type    = map(string)
  default = { "app" = "finops-govcloud" }
}
