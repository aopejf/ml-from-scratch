variable "project" {
  description = "Short project name, used in every resource name."
  type        = string
  default     = "opengate"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,7}$", var.project))
    error_message = "Use 2 to 8 lower-case letters and digits, starting with a letter. Storage account and Key Vault names are limited to 24 characters."
  }
}

variable "environment" {
  description = "Environment name, used in every resource name and as a tag."
  type        = string
  default     = "test"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,3}$", var.environment))
    error_message = "Use 2 to 4 lower-case letters and digits, starting with a letter."
  }
}

variable "region_a" {
  description = "Region that takes the traffic and holds the primary database."
  type        = string
  default     = "eastus2"
}

variable "region_b" {
  description = "Region that holds the database replica and takes over when region A fails."
  type        = string
  default     = "centralus"
}

variable "region_a_address_space" {
  description = "Address range of region A's virtual network."
  type        = string
  default     = "10.10.0.0/16"
}

variable "region_b_address_space" {
  description = "Address range of region B's virtual network. It does not overlap region A's, so the two can be peered later."
  type        = string
  default     = "10.20.0.0/16"
}

variable "gate_image" {
  description = "Repository and tag of the gate service image inside this project's registry. The deploy workflow sets it to the image it just pushed."
  type        = string
  default     = "opengate/gate:latest"
}

variable "gate_min_replicas" {
  description = "Fewest copies of the gate service kept running in each region. 0 lets an idle region cost nothing, at the price of a slow first request."
  type        = number
  default     = 0
}

variable "gate_max_replicas" {
  description = "Most copies of the gate service in each region."
  type        = number
  default     = 3
}

variable "gate_secret_name" {
  description = "Name of the Key Vault secret that becomes OPENGATE_SECRET. Terraform does not create the secret, so its value is never in state."
  type        = string
  default     = "opengate-secret"
}

variable "database_name" {
  description = "Name of the PostgreSQL database."
  type        = string
  default     = "opengate"
}

variable "postgres_sku" {
  description = "PostgreSQL compute size. It must be General Purpose or Memory Optimized, because the Burstable tier cannot have a read replica."
  type        = string
  default     = "GP_Standard_D2ds_v5"

  validation {
    condition     = !startswith(var.postgres_sku, "B_")
    error_message = "Burstable sizes (B_...) do not support read replicas."
  }
}

variable "postgres_version" {
  description = "PostgreSQL major version. The local drill runs on 17."
  type        = string
  default     = "17"
}

variable "postgres_storage_mb" {
  description = "PostgreSQL storage size. The replica uses the same size, which Azure requires before it will swap the two servers."
  type        = number
  default     = 32768
}

variable "replication_lag_alert_seconds" {
  description = "Alert when the replica is this many seconds behind. Sites keep about ten minutes of acknowledged events, so the alert has to fire well before that."
  type        = number
  default     = 300
}

variable "rate_limit_requests_per_minute" {
  description = "Requests one client address may send through Front Door in a minute. A site sends about 8 readings a second from one address, which is 480 a minute if each is its own request."
  type        = number
  default     = 1000
}

variable "log_daily_cap_gb" {
  description = "Daily ingestion cap of each Log Analytics workspace. Above it, logs stop for the rest of the day."
  type        = number
  default     = 1
}

variable "monthly_budget" {
  description = "Monthly budget for the whole subscription, in the subscription's billing currency."
  type        = number
  default     = 200
}

# The next three have no default on purpose. They are different for every
# person who runs this, and a default would end up in someone's deployment.

variable "alert_email" {
  description = "Address that receives monitoring and budget alerts."
  type        = string

  validation {
    condition     = can(regex("^[^@ ]+@[^@ ]+$", var.alert_email))
    error_message = "Give one email address."
  }
}

variable "github_repository" {
  description = "GitHub repository allowed to sign in as the deploy identity, as owner/name."
  type        = string

  validation {
    condition     = can(regex("^[^/ ]+/[^/ ]+$", var.github_repository))
    error_message = "Use the form owner/name."
  }
}

variable "github_environment" {
  description = "GitHub Actions environment allowed to sign in as the deploy identity. Jobs outside this environment get no token."
  type        = string
}
