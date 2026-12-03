data "azurerm_client_config" "current" {}

data "azurerm_subscription" "current" {}

locals {
  name = "${var.project}-${var.environment}"

  # Registry, vault, storage, database and Event Hubs names must be unique
  # across all of Azure. Six characters taken from the subscription id make
  # them unique without another input, and stay the same on every run.
  suffix = substr(sha256(data.azurerm_subscription.current.subscription_id), 0, 6)

  # The tag policy in governance.tf refuses a resource group without this tag.
  required_tag = "project"

  tags = {
    project     = var.project
    environment = var.environment
    managed_by  = "terraform"
  }
}

# Holds what both regions share: registry, vault, raw events, DNS, Front Door.
# A resource group needs a region for its own records, and that is region A.
resource "azurerm_resource_group" "shared" {
  name     = "rg-${local.name}-shared"
  location = var.region_a
  tags     = local.tags
}

module "region_a" {
  source = "./modules/region"

  name          = local.name
  region_key    = "a"
  location      = var.region_a
  address_space = var.region_a_address_space
  unique_suffix = local.suffix
  tags          = local.tags

  log_daily_cap_gb = var.log_daily_cap_gb

  container_registry_id           = azurerm_container_registry.main.id
  container_registry_login_server = azurerm_container_registry.main.login_server
  key_vault_id                    = azurerm_key_vault.main.id
  key_vault_uri                   = azurerm_key_vault.main.vault_uri
  raw_events_container_id         = azurerm_storage_container.raw_events.id
  eventhub_private_dns_zone_id    = azurerm_private_dns_zone.private_link["eventhub"].id

  gate_image        = var.gate_image
  gate_secret_name  = var.gate_secret_name
  gate_min_replicas = var.gate_min_replicas
  gate_max_replicas = var.gate_max_replicas
  front_door_id     = azurerm_cdn_frontdoor_profile.main.resource_guid

  # Region A's gate service reads and writes the primary.
  database_host = azurerm_postgresql_flexible_server.primary.fqdn
  database_name = azurerm_postgresql_flexible_server_database.opengate.name
}

module "region_b" {
  source = "./modules/region"

  name          = local.name
  region_key    = "b"
  location      = var.region_b
  address_space = var.region_b_address_space
  unique_suffix = local.suffix
  tags          = local.tags

  log_daily_cap_gb = var.log_daily_cap_gb

  container_registry_id           = azurerm_container_registry.main.id
  container_registry_login_server = azurerm_container_registry.main.login_server
  key_vault_id                    = azurerm_key_vault.main.id
  key_vault_uri                   = azurerm_key_vault.main.vault_uri
  raw_events_container_id         = azurerm_storage_container.raw_events.id
  eventhub_private_dns_zone_id    = azurerm_private_dns_zone.private_link["eventhub"].id

  gate_image        = var.gate_image
  gate_secret_name  = var.gate_secret_name
  gate_min_replicas = var.gate_min_replicas
  gate_max_replicas = var.gate_max_replicas
  front_door_id     = azurerm_cdn_frontdoor_profile.main.resource_guid

  # Region B's gate service uses the replica in its own region. It can only
  # read until the failover workflow promotes the replica.
  database_host = azurerm_postgresql_flexible_server.replica.fqdn
  database_name = azurerm_postgresql_flexible_server_database.opengate.name
}

locals {
  # The two regions side by side, for resources that exist once in each.
  regions = {
    a = module.region_a
    b = module.region_b
  }
}
