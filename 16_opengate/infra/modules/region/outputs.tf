output "resource_group_name" {
  description = "Resource group that holds this region's resources."
  value       = azurerm_resource_group.this.name
}

output "resource_group_tags" {
  description = "Tags on that resource group. The tests check them."
  value       = azurerm_resource_group.this.tags
}

output "location" {
  description = "Azure region."
  value       = azurerm_resource_group.this.location
}

output "virtual_network_id" {
  description = "This region's virtual network."
  value       = azurerm_virtual_network.this.id
}

output "private_endpoint_subnet_id" {
  description = "Subnet for private endpoints."
  value       = azurerm_subnet.endpoints.id
}

output "log_analytics_workspace_id" {
  description = "This region's Log Analytics workspace."
  value       = azurerm_log_analytics_workspace.this.id
}

output "container_apps_managed_resource_group_name" {
  description = "Resource group Azure creates for the Container Apps environment's load balancer."
  value       = azurerm_container_app_environment.this.infrastructure_resource_group_name
}

output "gate_app_name" {
  description = "Name of the gate container app."
  value       = azurerm_container_app.gate.name
}

output "gate_fqdn" {
  description = "Public host name of the gate container app. Front Door uses it as an origin."
  value       = azurerm_container_app.gate.ingress[0].fqdn
}

output "gate_identity_name" {
  description = "Name of the gate service's managed identity. It is also its PostgreSQL user name."
  value       = azurerm_user_assigned_identity.gate.name
}

output "worker_identity_name" {
  description = "Name of the stream worker's managed identity."
  value       = azurerm_user_assigned_identity.worker.name
}

output "eventhub_namespace_name" {
  description = "Event Hubs namespace."
  value       = azurerm_eventhub_namespace.this.name
}

output "eventhub_name" {
  description = "Event hub the site events go to."
  value       = azurerm_eventhub.site_events.name
}

output "eventhub_consumer_group_name" {
  description = "Consumer group the stream worker reads with."
  value       = azurerm_eventhub_consumer_group.stream_worker.name
}
