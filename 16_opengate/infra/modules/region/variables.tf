variable "name" {
  description = "Project and environment, for example opengate-test. Every resource name starts from it."
  type        = string
}

variable "region_key" {
  description = "Short label for this region inside names: a or b."
  type        = string
}

variable "location" {
  description = "Azure region."
  type        = string
}

variable "address_space" {
  description = "Address range of this region's virtual network, as a /16."
  type        = string
}

variable "unique_suffix" {
  description = "Characters added to names that must be unique across all of Azure."
  type        = string
}

variable "tags" {
  description = "Tags put on every resource."
  type        = map(string)
}

variable "log_daily_cap_gb" {
  description = "Daily ingestion cap of the Log Analytics workspace."
  type        = number
}

# Shared resources, created by the root module

variable "container_registry_id" {
  description = "Registry the images are pulled from."
  type        = string
}

variable "container_registry_login_server" {
  description = "Host name of that registry."
  type        = string
}

variable "key_vault_id" {
  description = "Vault that holds the gate service's secret."
  type        = string
}

variable "key_vault_uri" {
  description = "Address of that vault, ending in a slash."
  type        = string
}

variable "raw_events_container_id" {
  description = "Blob container the stream worker writes raw events to."
  type        = string
}

variable "eventhub_private_dns_zone_id" {
  description = "Private DNS zone that Event Hubs private endpoints register in."
  type        = string
}

# Gate service

variable "gate_image" {
  description = "Repository and tag of the gate image inside the registry."
  type        = string
}

variable "gate_secret_name" {
  description = "Name of the Key Vault secret that becomes OPENGATE_SECRET."
  type        = string
}

variable "gate_min_replicas" {
  description = "Fewest copies of the gate service kept running. 0 means it stops when idle."
  type        = number
  default     = 0
}

variable "gate_max_replicas" {
  description = "Most copies of the gate service."
  type        = number
  default     = 3
}

variable "front_door_id" {
  description = "Id of the Front Door profile. The gate service refuses requests whose X-Azure-FDID header is anything else."
  type        = string
}

variable "database_host" {
  description = "Host name of the PostgreSQL server this region's gate service uses."
  type        = string
}

variable "database_name" {
  description = "Name of the PostgreSQL database."
  type        = string
}
