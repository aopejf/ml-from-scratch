# Everything that exists once in each region. The root module uses this module
# twice, for region A and region B.

locals {
  name = "${var.name}-${var.region_key}"

  gate_port = 8000
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${local.name}"
  location = var.location
  tags     = var.tags
}

# Network

resource "azurerm_virtual_network" "this" {
  name                = "vnet-${local.name}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  address_space       = [var.address_space]
  tags                = var.tags
}

# Container Apps needs a subnet of its own, handed over to the service.
resource "azurerm_subnet" "apps" {
  name                 = "snet-apps"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.address_space, 7, 0)]

  delegation {
    name = "container-apps"

    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

# Private endpoints for the database, Event Hubs and storage live here.
resource "azurerm_subnet" "endpoints" {
  name                 = "snet-endpoints"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.address_space, 8, 2)]
}

# Logs

resource "azurerm_log_analytics_workspace" "this" {
  name                = "log-${local.name}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags

  # Log Analytics bills by the gigabyte. The cap stops a noisy service from
  # spending the budget. Past the cap, logs are dropped until the next day.
  daily_quota_gb = var.log_daily_cap_gb
}

# Identities
#
# Each service has its own identity with only the roles it uses. Azure hands
# the service a short-lived token, so no password or key is stored anywhere.

resource "azurerm_user_assigned_identity" "gate" {
  name                = "id-${local.name}-gate"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tags                = var.tags
}

# Pull its image.
resource "azurerm_role_assignment" "gate_acr_pull" {
  scope                = var.container_registry_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.gate.principal_id
  principal_type       = "ServicePrincipal"
}

# Read OPENGATE_SECRET. This role reads secret values and changes nothing.
resource "azurerm_role_assignment" "gate_key_vault" {
  scope                = var.key_vault_id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.gate.principal_id
  principal_type       = "ServicePrincipal"
}

# Put site events on the hub. Event Hubs has no public address, so the sites
# hand their events to the gate service and it forwards them.
resource "azurerm_role_assignment" "gate_eventhub_send" {
  scope                = azurerm_eventhub.site_events.id
  role_definition_name = "Azure Event Hubs Data Sender"
  principal_id         = azurerm_user_assigned_identity.gate.principal_id
  principal_type       = "ServicePrincipal"
}

# The stream worker reads the hub, applies events to the database and keeps
# the raw copy. Its container app is not built yet. The identity and roles
# are here so that adding the app later changes no permissions.
resource "azurerm_user_assigned_identity" "worker" {
  name                = "id-${local.name}-worker"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tags                = var.tags
}

resource "azurerm_role_assignment" "worker_acr_pull" {
  scope                = var.container_registry_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "worker_eventhub_receive" {
  scope                = azurerm_eventhub.site_events.id
  role_definition_name = "Azure Event Hubs Data Receiver"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
  principal_type       = "ServicePrincipal"
}

# Write raw events, in the one container and nowhere else in the account.
resource "azurerm_role_assignment" "worker_raw_events" {
  scope                = var.raw_events_container_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.worker.principal_id
  principal_type       = "ServicePrincipal"
}

# Container Apps

resource "azurerm_container_app_environment" "this" {
  name                = "cae-${local.name}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tags                = var.tags

  infrastructure_subnet_id = azurerm_subnet.apps.id

  # Front Door Standard reaches the apps over the internet, so the
  # environment's load balancer is public. See frontdoor.tf in the root.
  internal_load_balancer_enabled = false

  # Azure puts the environment's load balancer in a resource group of its
  # own. Naming it here lets the tag policy in the root refer to it.
  infrastructure_resource_group_name = "rg-${local.name}-container-apps"

  logs_destination           = "log-analytics"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  # Pay per use, nothing reserved. This is what lets the apps scale to zero.
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
}

resource "azurerm_container_app" "gate" {
  name                         = "ca-${local.name}-gate"
  resource_group_name          = azurerm_resource_group.this.name
  container_app_environment_id = azurerm_container_app_environment.this.id
  workload_profile_name        = "Consumption"
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.gate.id]
  }

  # Pull the image as the managed identity. The registry has no admin user.
  registry {
    server   = var.container_registry_login_server
    identity = azurerm_user_assigned_identity.gate.id
  }

  # Container Apps reads the value from Key Vault as the managed identity.
  # The value is never in Terraform's files or state.
  secret {
    name                = "opengate-secret"
    key_vault_secret_id = "${var.key_vault_uri}secrets/${var.gate_secret_name}"
    identity            = azurerm_user_assigned_identity.gate.id
  }

  ingress {
    external_enabled           = true
    target_port                = local.gate_port
    transport                  = "auto"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.gate_min_replicas
    max_replicas = var.gate_max_replicas

    container {
      name   = "gate"
      image  = "${var.container_registry_login_server}/${var.gate_image}"
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "OPENGATE_DATABASE_HOST"
        value = var.database_host
      }

      env {
        name  = "OPENGATE_DATABASE_NAME"
        value = var.database_name
      }

      # PostgreSQL knows a managed identity by its name.
      env {
        name  = "OPENGATE_DATABASE_USER"
        value = azurerm_user_assigned_identity.gate.name
      }

      env {
        name  = "OPENGATE_FRONT_DOOR_ID"
        value = var.front_door_id
      }

      # Named in the health answer, so the failover drill can see through
      # Front Door which region is answering.
      env {
        name  = "OPENGATE_REGION"
        value = var.region_key
      }

      env {
        name        = "OPENGATE_SECRET"
        secret_name = "opengate-secret"
      }

      # Tells the Azure SDK which managed identity to ask a token for.
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.gate.client_id
      }

      # Restart a copy that stops answering. /livez asks the database nothing, so a database outage does not
      # restart every copy over and over.
      liveness_probe {
        transport = "HTTP"
        port      = local.gate_port
        path      = "/livez"
      }

      # Send no traffic to a copy whose database cannot be reached.
      readiness_probe {
        transport = "HTTP"
        port      = local.gate_port
        path      = "/healthz"
      }
    }

    http_scale_rule {
      name                = "http"
      concurrent_requests = "50"
    }
  }

  # The app cannot start until its identity may pull the image and read the
  # secret.
  depends_on = [
    azurerm_role_assignment.gate_acr_pull,
    azurerm_role_assignment.gate_key_vault,
  ]
}

# Event Hubs

resource "azurerm_eventhub_namespace" "this" {
  name                = "evhns-${local.name}-${var.unique_suffix}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  tags                = var.tags

  # One throughput unit takes 1,000 events a second. The chain sends about 216.
  sku                  = "Standard"
  capacity             = 1
  auto_inflate_enabled = false

  # No shared access keys. Senders and readers sign in with Entra ID and
  # need a role on the hub.
  local_authentication_enabled = false

  # Reachable only through the private endpoint below.
  public_network_access_enabled = false

  minimum_tls_version = "1.2"
}

resource "azurerm_eventhub" "site_events" {
  name         = "site-events"
  namespace_id = azurerm_eventhub_namespace.this.id

  # Events of one site share a partition key and so stay in order. Four
  # partitions let four readers work side by side.
  partition_count = 4

  # Days. If the stream worker is down, events wait here. 7 is the most the
  # Standard tier keeps.
  message_retention = 7
}

resource "azurerm_eventhub_consumer_group" "stream_worker" {
  name                = "stream-worker"
  namespace_name      = azurerm_eventhub_namespace.this.name
  eventhub_name       = azurerm_eventhub.site_events.name
  resource_group_name = azurerm_resource_group.this.name
}

resource "azurerm_private_endpoint" "eventhub" {
  name                = "pe-${local.name}-eventhub"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  subnet_id           = azurerm_subnet.endpoints.id
  tags                = var.tags

  private_service_connection {
    name                           = "eventhub"
    private_connection_resource_id = azurerm_eventhub_namespace.this.id
    subresource_names              = ["namespace"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [var.eventhub_private_dns_zone_id]
  }
}

resource "azurerm_monitor_diagnostic_setting" "eventhub" {
  name                       = "to-log-analytics"
  target_resource_id         = azurerm_eventhub_namespace.this.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  enabled_log {
    category = "OperationalLogs"
  }
}
