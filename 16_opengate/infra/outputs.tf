# Workflow files read these with `terraform output -raw <name>`.

# Sign-in for GitHub Actions (azure/login with OIDC). None of these is a secret.

output "github_client_id" {
  description = "Client id of the identity GitHub Actions signs in as."
  value       = azurerm_user_assigned_identity.github.client_id
}

output "tenant_id" {
  description = "Entra tenant of the subscription."
  value       = data.azurerm_client_config.current.tenant_id
}

output "subscription_id" {
  description = "Subscription everything is deployed to."
  value       = data.azurerm_subscription.current.subscription_id
}

# Build and deploy

output "container_registry_name" {
  description = "Registry the gate image is pushed to."
  value       = azurerm_container_registry.main.name
}

output "container_registry_login_server" {
  description = "Host name to tag the gate image with."
  value       = azurerm_container_registry.main.login_server
}

output "key_vault_name" {
  description = "Vault that holds the gate service's secret."
  value       = azurerm_key_vault.main.name
}

output "gate_secret_name" {
  description = "Name of the Key Vault secret the workflow has to set before the gate apps can start."
  value       = var.gate_secret_name
}

output "front_door_host_name" {
  description = "The one address the gates call."
  value       = azurerm_cdn_frontdoor_endpoint.gate.host_name
}

output "front_door_id" {
  description = "Value of the X-Azure-FDID header on every request that came through this Front Door."
  value       = azurerm_cdn_frontdoor_profile.main.resource_guid
}

# Regions

output "region_a_resource_group" {
  description = "Resource group of region A."
  value       = module.region_a.resource_group_name
}

output "region_b_resource_group" {
  description = "Resource group of region B."
  value       = module.region_b.resource_group_name
}

output "region_a_gate_app_name" {
  description = "Gate container app in region A."
  value       = module.region_a.gate_app_name
}

output "region_b_gate_app_name" {
  description = "Gate container app in region B."
  value       = module.region_b.gate_app_name
}

output "region_a_gate_fqdn" {
  description = "Direct address of region A's gate app. It refuses requests that did not come through Front Door."
  value       = module.region_a.gate_fqdn
}

output "region_b_gate_fqdn" {
  description = "Direct address of region B's gate app. It refuses requests that did not come through Front Door."
  value       = module.region_b.gate_fqdn
}

output "region_a_eventhub_namespace" {
  description = "Event Hubs namespace in region A."
  value       = module.region_a.eventhub_namespace_name
}

output "region_b_eventhub_namespace" {
  description = "Event Hubs namespace in region B."
  value       = module.region_b.eventhub_namespace_name
}

output "eventhub_name" {
  description = "Name of the event hub. It is the same in both namespaces."
  value       = module.region_a.eventhub_name
}

output "raw_events_storage_account" {
  description = "Storage account that holds the raw events."
  value       = azurerm_storage_account.raw.name
}

# Database

output "postgres_database_name" {
  description = "Name of the database on both servers."
  value       = azurerm_postgresql_flexible_server_database.opengate.name
}

output "postgres_primary_name" {
  description = "Primary PostgreSQL server, in region A."
  value       = azurerm_postgresql_flexible_server.primary.name
}

output "postgres_primary_resource_group" {
  description = "Resource group of the primary PostgreSQL server."
  value       = azurerm_postgresql_flexible_server.primary.resource_group_name
}

# Azure does not promote the replica by itself. The failover workflow does it
# with these two values.

output "postgres_replica_name" {
  description = "Replica PostgreSQL server, in region B. The failover workflow promotes this server."
  value       = azurerm_postgresql_flexible_server.replica.name
}

output "postgres_replica_resource_group" {
  description = "Resource group of the replica PostgreSQL server."
  value       = azurerm_postgresql_flexible_server.replica.resource_group_name
}

# The gate services sign in to PostgreSQL as their managed identity. A workflow
# has to create a database role with each of these names, with SQL, on the
# primary. The replica copies the roles.

output "region_a_gate_database_user" {
  description = "Database role region A's gate service signs in as."
  value       = module.region_a.gate_identity_name
}

output "region_b_gate_database_user" {
  description = "Database role region B's gate service signs in as."
  value       = module.region_b.gate_identity_name
}
