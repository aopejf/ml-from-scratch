# Checks on the region module by itself, with made-up inputs in place of the
# shared resources. Nothing here talks to Azure.

mock_provider "azurerm" {}

variables {
  name          = "opengate-test"
  region_key    = "a"
  location      = "eastus2"
  address_space = "10.10.0.0/16"
  unique_suffix = "abc123"
  tags          = { project = "opengate", environment = "test" }

  log_daily_cap_gb = 1

  container_registry_id           = "/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-example/providers/Microsoft.ContainerRegistry/registries/acrexample"
  container_registry_login_server = "acrexample.azurecr.io"
  key_vault_id                    = "/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-example/providers/Microsoft.KeyVault/vaults/kv-example"
  key_vault_uri                   = "https://kv-example.vault.azure.net/"
  raw_events_container_id         = "/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-example/providers/Microsoft.Storage/storageAccounts/stexample/blobServices/default/containers/raw-events"
  eventhub_private_dns_zone_id    = "/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-example/providers/Microsoft.Network/privateDnsZones/privatelink.servicebus.windows.net"

  gate_image       = "opengate/gate:latest"
  gate_secret_name = "opengate-secret"
  front_door_id    = "00000000-0000-0000-0000-000000000005"
  database_host    = "psql-example.postgres.database.azure.com"
  database_name    = "opengate"
}

run "event_hubs_is_private_and_keyless" {
  command = plan

  module {
    source = "./modules/region"
  }

  assert {
    condition     = azurerm_eventhub_namespace.this.public_network_access_enabled == false
    error_message = "Event Hubs must not have a public address."
  }

  assert {
    condition     = azurerm_eventhub_namespace.this.local_authentication_enabled == false
    error_message = "Event Hubs shared access keys must be off."
  }

  assert {
    condition     = azurerm_eventhub_namespace.this.sku == "Standard" && azurerm_eventhub_namespace.this.capacity == 1
    error_message = "Event Hubs is meant to be Standard with one throughput unit."
  }

  assert {
    condition     = one(azurerm_private_endpoint.eventhub.private_service_connection[*].subresource_names) == tolist(["namespace"])
    error_message = "Event Hubs needs a private endpoint, or nothing can reach it."
  }
}

run "gate_app_matches_the_service" {
  command = plan

  module {
    source = "./modules/region"
  }

  assert {
    condition     = azurerm_container_app.gate.ingress[0].target_port == 8000
    error_message = "The gate service listens on port 8000."
  }

  assert {
    condition     = azurerm_container_app.gate.template[0].min_replicas == 0
    error_message = "With no value given, the gate app must be able to scale to zero."
  }

  assert {
    condition     = azurerm_container_app.gate.identity[0].type == "UserAssigned"
    error_message = "The gate app must run as a user-assigned managed identity."
  }

  assert {
    condition     = azurerm_container_app.gate.template[0].container[0].liveness_probe[0].path == "/livez"
    error_message = "The restart probe must ask /livez, which does not depend on the database."
  }

  assert {
    condition     = azurerm_container_app.gate.template[0].container[0].readiness_probe[0].path == "/healthz"
    error_message = "The readiness probe must ask /healthz, which fails while the database is away."
  }

  assert {
    condition = toset([for e in azurerm_container_app.gate.template[0].container[0].env : e.name]) == toset([
      "OPENGATE_DATABASE_HOST",
      "OPENGATE_DATABASE_NAME",
      "OPENGATE_DATABASE_USER",
      "OPENGATE_FRONT_DOOR_ID",
      "OPENGATE_REGION",
      "OPENGATE_SECRET",
      "AZURE_CLIENT_ID",
    ])
    error_message = "The gate service reads exactly these environment variables."
  }

  # The secret must come from Key Vault, never from a value in this code.
  assert {
    condition = alltrue([
      for s in azurerm_container_app.gate.secret :
      s.key_vault_secret_id == "https://kv-example.vault.azure.net/secrets/opengate-secret"
    ])
    error_message = "OPENGATE_SECRET must be a Key Vault reference."
  }

  assert {
    condition     = azurerm_container_app.gate.template[0].container[0].image == "acrexample.azurecr.io/opengate/gate:latest"
    error_message = "The image must come from the project's registry."
  }
}

run "resource_group_and_logs" {
  command = plan

  module {
    source = "./modules/region"
  }

  assert {
    condition     = azurerm_resource_group.this.tags == tomap({ project = "opengate", environment = "test" })
    error_message = "The region's resource group must carry the tags it is given."
  }

  assert {
    condition     = azurerm_log_analytics_workspace.this.daily_quota_gb == 1
    error_message = "The Log Analytics workspace must have the daily cap."
  }
}
