resource "azurerm_monitor_action_group" "alerts" {
  name                = "ag-${local.name}"
  resource_group_name = azurerm_resource_group.shared.name
  short_name          = "opengate"
  tags                = local.tags

  email_receiver {
    name                    = "alerts"
    email_address           = var.alert_email
    use_common_alert_schema = true
  }
}

# Alerts

# How far the replica is behind is how much a forced promotion would lose. The
# sites send those events again, but only while they still keep them.
resource "azurerm_monitor_metric_alert" "replication_lag" {
  name                = "alert-${local.name}-replication-lag"
  resource_group_name = module.region_b.resource_group_name
  scopes              = [azurerm_postgresql_flexible_server.replica.id]
  description         = "The PostgreSQL replica in region B is more than ${var.replication_lag_alert_seconds} seconds behind the primary."
  severity            = 2
  frequency           = "PT1M"
  window_size         = "PT5M"
  tags                = local.tags

  # Azure reports this metric on the replica, not on the primary.
  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "physical_replication_delay_in_seconds"
    aggregation      = "Maximum"
    operator         = "GreaterThan"
    threshold        = var.replication_lag_alert_seconds
  }

  action {
    action_group_id = azurerm_monitor_action_group.alerts.id
  }
}

# Front Door fails over without telling anyone. This alert is how a person
# learns that a region stopped passing its health probe.
resource "azurerm_monitor_metric_alert" "origin_health" {
  name                = "alert-${local.name}-origin-health"
  resource_group_name = azurerm_resource_group.shared.name
  scopes              = [azurerm_cdn_frontdoor_profile.main.id]
  description         = "Fewer than half of Front Door's health probes to one of the regions are passing."
  severity            = 1
  frequency           = "PT1M"
  window_size         = "PT5M"
  tags                = local.tags

  criteria {
    metric_namespace = "Microsoft.Cdn/profiles"
    metric_name      = "OriginHealthPercentage"
    aggregation      = "Average"
    operator         = "LessThan"
    threshold        = 50

    # Judge each origin by itself. Averaged together, one healthy region
    # would hide the other.
    dimension {
      name     = "Origin"
      operator = "Include"
      values   = ["*"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.alerts.id
  }
}

# Logs
#
# Each resource sends its logs to the workspace in its own region. The Event
# Hubs namespaces do the same inside the region module.

resource "azurerm_monitor_diagnostic_setting" "key_vault" {
  name                       = "to-log-analytics"
  target_resource_id         = azurerm_key_vault.main.id
  log_analytics_workspace_id = module.region_a.log_analytics_workspace_id

  # Who read or changed which secret.
  enabled_log {
    category = "AuditEvent"
  }
}

resource "azurerm_monitor_diagnostic_setting" "postgres_primary" {
  name                       = "to-log-analytics"
  target_resource_id         = azurerm_postgresql_flexible_server.primary.id
  log_analytics_workspace_id = module.region_a.log_analytics_workspace_id

  enabled_log {
    category = "PostgreSQLLogs"
  }
}

resource "azurerm_monitor_diagnostic_setting" "postgres_replica" {
  name                       = "to-log-analytics"
  target_resource_id         = azurerm_postgresql_flexible_server.replica.id
  log_analytics_workspace_id = module.region_b.log_analytics_workspace_id

  enabled_log {
    category = "PostgreSQLLogs"
  }
}

# Front Door belongs to no region, so its logs go to both workspaces and can
# still be read when one region is down.
resource "azurerm_monitor_diagnostic_setting" "front_door" {
  for_each = local.regions

  name                       = "to-log-analytics-${each.key}"
  target_resource_id         = azurerm_cdn_frontdoor_profile.main.id
  log_analytics_workspace_id = each.value.log_analytics_workspace_id

  # Failed health probes and firewall decisions. The access log is left out:
  # at about 216 requests a second it would use up the workspace's daily cap.
  enabled_log {
    category = "FrontDoorHealthProbeLog"
  }

  enabled_log {
    category = "FrontDoorWebApplicationFirewallLog"
  }
}
