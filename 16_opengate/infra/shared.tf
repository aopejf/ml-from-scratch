# Container Registry

resource "azurerm_container_registry" "main" {
  name                = "acr${var.project}${var.environment}${local.suffix}"
  resource_group_name = azurerm_resource_group.shared.name
  location            = azurerm_resource_group.shared.location
  sku                 = "Basic"
  tags                = local.tags

  # No shared user name and password. The container apps pull with their
  # managed identity and GitHub pushes with its own.
  admin_enabled = false
}

# Key Vault

resource "azurerm_key_vault" "main" {
  name                = "kv-${local.name}-${local.suffix}"
  resource_group_name = azurerm_resource_group.shared.name
  location            = azurerm_resource_group.shared.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"
  tags                = local.tags

  # Access is given with role assignments, the same way as everything else,
  # and not with the vault's own access policies.
  rbac_authorization_enabled = true

  # A deleted secret, or the deleted vault, can be recovered for 7 days and
  # nobody can cut that short. 7 is the shortest period Azure allows.
  purge_protection_enabled   = true
  soft_delete_retention_days = 7

  # The vault keeps its public address. Container Apps reads the secret from
  # outside the virtual network and the deploy workflow writes it from GitHub.
}

# Storage for raw events

resource "azurerm_storage_account" "raw" {
  name                = "st${var.project}${var.environment}${local.suffix}"
  resource_group_name = azurerm_resource_group.shared.name
  location            = azurerm_resource_group.shared.location
  account_kind        = "StorageV2"
  account_tier        = "Standard"
  access_tier         = "Hot"
  tags                = local.tags

  # GRS keeps a second copy in the paired region. For the default regions the
  # pair of East US 2 is Central US, which is region B. The archive tier used
  # below is not available with zone-redundant storage.
  account_replication_type = "GRS"

  # Nothing in the account can be read without signing in.
  allow_nested_items_to_be_public = false

  # No account keys and no SAS tokens made from them. Every caller signs in
  # with Entra ID and gets a role.
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true

  # Reachable only through the private endpoints below.
  public_network_access_enabled = false

  min_tls_version            = "TLS1_2"
  https_traffic_only_enabled = true
}

resource "azurerm_storage_container" "raw_events" {
  name                  = "raw-events"
  storage_account_id    = azurerm_storage_account.raw.id
  container_access_type = "private"
}

# Raw events are read often for a month and rarely after that. Archive has a
# 180 day minimum charge, so deletion waits until that has passed.
resource "azurerm_storage_management_policy" "raw" {
  storage_account_id = azurerm_storage_account.raw.id

  rule {
    name    = "age-out-raw-events"
    enabled = true

    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["${azurerm_storage_container.raw_events.name}/"]
    }

    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than    = 30
        tier_to_archive_after_days_since_modification_greater_than = 90
        delete_after_days_since_modification_greater_than          = 365
      }
    }
  }
}

# Private DNS
#
# Inside the virtual networks these zones answer with the private endpoint's
# address in place of the public one. The zone names are fixed by Azure.

locals {
  private_dns_zones = {
    postgres = "privatelink.postgres.database.azure.com"
    eventhub = "privatelink.servicebus.windows.net"
    blob     = "privatelink.blob.core.windows.net"
  }

  # Every zone is linked to both virtual networks.
  private_dns_links = {
    for pair in setproduct(keys(local.private_dns_zones), keys(local.regions)) :
    "${pair[0]}-${pair[1]}" => { zone = pair[0], region = pair[1] }
  }
}

resource "azurerm_private_dns_zone" "private_link" {
  for_each = local.private_dns_zones

  name                = each.value
  resource_group_name = azurerm_resource_group.shared.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "private_link" {
  for_each = local.private_dns_links

  name                  = "link-${each.key}"
  resource_group_name   = azurerm_resource_group.shared.name
  private_dns_zone_name = azurerm_private_dns_zone.private_link[each.value.zone].name
  virtual_network_id    = local.regions[each.value.region].virtual_network_id
  tags                  = local.tags
}

# One endpoint in each region, so the stream worker in either region can write
# raw events without the account having a public address.
resource "azurerm_private_endpoint" "storage" {
  for_each = local.regions

  name                = "pe-${local.name}-${each.key}-blob"
  resource_group_name = each.value.resource_group_name
  location            = each.value.location
  subnet_id           = each.value.private_endpoint_subnet_id
  tags                = local.tags

  private_service_connection {
    name                           = "blob"
    private_connection_resource_id = azurerm_storage_account.raw.id
    subresource_names              = ["blob"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.private_link["blob"].id]
  }
}
