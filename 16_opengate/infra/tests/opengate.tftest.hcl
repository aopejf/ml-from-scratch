# Checks on the whole configuration. Nothing here talks to Azure: the provider
# is mocked and every run only plans.
#
# Run from the infra folder: terraform test

mock_provider "azurerm" {
  # A mocked data source returns random text, which is refused wherever the
  # configuration needs a real-looking tenant or subscription id.
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "00000000-0000-0000-0000-000000000001"
      subscription_id = "00000000-0000-0000-0000-000000000002"
      client_id       = "00000000-0000-0000-0000-000000000003"
      object_id       = "00000000-0000-0000-0000-000000000004"
    }
  }

  mock_data "azurerm_subscription" {
    defaults = {
      id              = "/subscriptions/00000000-0000-0000-0000-000000000002"
      subscription_id = "00000000-0000-0000-0000-000000000002"
      tenant_id       = "00000000-0000-0000-0000-000000000001"
    }
  }
}

# A resource id is normally unknown until apply. Giving the primary a fixed id
# during plan lets a test compare it with the replica's source server.
override_resource {
  target          = azurerm_postgresql_flexible_server.primary
  override_during = plan
  values = {
    id = "/subscriptions/00000000-0000-0000-0000-000000000002/resourceGroups/rg-opengate-test-a/providers/Microsoft.DBforPostgreSQL/flexibleServers/psql-opengate-test-a"
  }
}

variables {
  alert_email        = "alerts@example.com"
  github_repository  = "example-org/example-repo"
  github_environment = "test"
}

run "database_has_no_public_address" {
  command = plan

  assert {
    condition     = azurerm_postgresql_flexible_server.primary.public_network_access_enabled == false
    error_message = "The primary database must not have a public address."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.public_network_access_enabled == false
    error_message = "The replica database must not have a public address."
  }

  assert {
    condition     = one(azurerm_private_endpoint.postgres_primary.private_service_connection[*].subresource_names) == tolist(["postgresqlServer"])
    error_message = "The primary needs a private endpoint, or nothing can reach it."
  }

  assert {
    condition     = one(azurerm_private_endpoint.postgres_replica.private_service_connection[*].subresource_names) == tolist(["postgresqlServer"])
    error_message = "The replica needs its own private endpoint in region B."
  }
}

run "database_password_sign_in_is_off" {
  command = plan

  assert {
    condition     = azurerm_postgresql_flexible_server.primary.authentication[0].password_auth_enabled == false
    error_message = "Password sign-in must be off on the primary."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.primary.authentication[0].active_directory_auth_enabled == true
    error_message = "Entra sign-in must be on for the primary."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.authentication[0].password_auth_enabled == false
    error_message = "Password sign-in must be off on the replica. After a promotion it is the only database."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.authentication[0].active_directory_auth_enabled == true
    error_message = "Entra sign-in must be on for the replica."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.primary.administrator_password == null
    error_message = "No administrator password may be set."
  }
}

run "replica_is_in_region_b_and_follows_the_primary" {
  command = plan

  assert {
    condition     = azurerm_postgresql_flexible_server.primary.location == var.region_a
    error_message = "The primary must be in region A."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.location == var.region_b
    error_message = "The replica must be in region B."
  }

  assert {
    condition     = var.region_a != var.region_b
    error_message = "Region A and region B must be different regions."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.create_mode == "Replica"
    error_message = "The server in region B must be created as a replica."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.source_server_id == azurerm_postgresql_flexible_server.primary.id
    error_message = "The replica must copy from the primary."
  }

  assert {
    condition     = azurerm_postgresql_flexible_server.replica.sku_name == azurerm_postgresql_flexible_server.primary.sku_name
    error_message = "The replica must be the same size as the primary."
  }

  assert {
    condition     = output.postgres_replica_name == azurerm_postgresql_flexible_server.replica.name
    error_message = "The failover workflow reads the replica's name from this output."
  }

  assert {
    condition     = output.postgres_replica_resource_group == module.region_b.resource_group_name
    error_message = "The failover workflow reads the replica's resource group from this output."
  }
}

run "burstable_database_is_refused" {
  command = plan

  variables {
    postgres_sku = "B_Standard_B1ms"
  }

  # Read replicas do not work on the Burstable tier.
  expect_failures = [var.postgres_sku]
}

run "key_vault_keeps_deleted_secrets" {
  command = plan

  assert {
    condition     = azurerm_key_vault.main.purge_protection_enabled == true
    error_message = "Key Vault purge protection must be on."
  }

  assert {
    condition     = azurerm_key_vault.main.rbac_authorization_enabled == true
    error_message = "Key Vault must use role assignments, not access policies."
  }
}

run "storage_has_no_public_access" {
  command = plan

  assert {
    condition     = azurerm_storage_account.raw.allow_nested_items_to_be_public == false
    error_message = "Blobs must not be readable without signing in."
  }

  assert {
    condition     = azurerm_storage_account.raw.public_network_access_enabled == false
    error_message = "The storage account must not have a public address."
  }

  assert {
    condition     = azurerm_storage_account.raw.shared_access_key_enabled == false
    error_message = "Storage account keys must be off."
  }

  assert {
    condition     = azurerm_storage_container.raw_events.container_access_type == "private"
    error_message = "The raw events container must be private."
  }

  assert {
    condition     = length(azurerm_private_endpoint.storage) == 2
    error_message = "Each region needs a private endpoint to the storage account."
  }
}

run "raw_events_move_to_cheaper_tiers_then_go" {
  command = plan

  assert {
    condition     = azurerm_storage_management_policy.raw.rule[0].enabled == true
    error_message = "The lifecycle rule must be enabled."
  }

  assert {
    condition = (
      azurerm_storage_management_policy.raw.rule[0].actions[0].base_blob[0].tier_to_cool_after_days_since_modification_greater_than <
      azurerm_storage_management_policy.raw.rule[0].actions[0].base_blob[0].tier_to_archive_after_days_since_modification_greater_than
    )
    error_message = "Blobs must move to cool before they move to archive."
  }

  assert {
    condition = (
      azurerm_storage_management_policy.raw.rule[0].actions[0].base_blob[0].delete_after_days_since_modification_greater_than >=
      azurerm_storage_management_policy.raw.rule[0].actions[0].base_blob[0].tier_to_archive_after_days_since_modification_greater_than + 180
    )
    error_message = "Blobs must stay in archive for its 180 day minimum before they are deleted."
  }
}

run "registry_has_no_admin_user" {
  command = plan

  assert {
    condition     = azurerm_container_registry.main.admin_enabled == false
    error_message = "The registry's admin user must be off."
  }

  assert {
    condition     = azurerm_container_registry.main.sku == "Basic"
    error_message = "The registry is meant to be Basic."
  }
}

run "budget_warns_at_50_80_and_100_percent" {
  command = plan

  assert {
    condition     = toset([for n in azurerm_consumption_budget_subscription.main.notification : n.threshold]) == toset([50, 80, 100])
    error_message = "The budget must notify at 50, 80 and 100 percent."
  }

  assert {
    condition     = alltrue([for n in azurerm_consumption_budget_subscription.main.notification : n.contact_emails == tolist([var.alert_email])])
    error_message = "Every budget notification must go to the alert address."
  }

  assert {
    condition     = azurerm_consumption_budget_subscription.main.amount == var.monthly_budget
    error_message = "The budget amount must come from the variable."
  }
}

run "every_resource_group_is_tagged" {
  command = plan

  assert {
    condition = alltrue([
      for tags in [
        azurerm_resource_group.shared.tags,
        module.region_a.resource_group_tags,
        module.region_b.resource_group_tags,
      ] :
      # lookup, not tags["project"], so a missing tag fails this test instead
      # of stopping the whole file with an error.
      lookup(tags, "project", "") == var.project &&
      lookup(tags, "environment", "") == var.environment &&
      lookup(tags, "managed_by", "") == "terraform"
    ])
    error_message = "Every resource group must carry the project, environment and managed_by tags."
  }

  # The tag the policy demands must be one the resource groups really have.
  assert {
    condition     = jsondecode(azurerm_subscription_policy_assignment.require_tag.parameters).tagName.value == "project"
    error_message = "The tag policy must require the project tag."
  }
}

run "policy_keeps_resources_in_the_two_regions" {
  command = plan

  assert {
    condition     = toset(jsondecode(azurerm_subscription_policy_assignment.allowed_locations.parameters).listOfAllowedLocations.value) == toset([var.region_a, var.region_b])
    error_message = "Resources must be limited to region A and region B."
  }

  assert {
    condition     = toset(jsondecode(azurerm_subscription_policy_assignment.allowed_locations_resource_groups.parameters).listOfAllowedLocations.value) == toset([var.region_a, var.region_b])
    error_message = "Resource groups must be limited to region A and region B."
  }

  assert {
    condition     = endswith(azurerm_subscription_policy_assignment.allowed_locations.policy_definition_id, "/e56962a6-4747-49cd-b67b-bf8b01975c4c")
    error_message = "This must be the built-in Allowed locations policy."
  }
}

run "front_door_prefers_region_a" {
  command = plan

  assert {
    condition     = azurerm_cdn_frontdoor_origin.region_a.priority == 1
    error_message = "Region A must be the first choice (priority 1)."
  }

  assert {
    condition     = azurerm_cdn_frontdoor_origin.region_b.priority == 2
    error_message = "Region B must be the fallback (priority 2)."
  }

  assert {
    condition     = azurerm_cdn_frontdoor_origin.region_a.enabled && azurerm_cdn_frontdoor_origin.region_b.enabled
    error_message = "Both origins must be enabled."
  }

  assert {
    condition     = azurerm_cdn_frontdoor_origin_group.gate.health_probe[0].path == "/healthz"
    error_message = "Front Door must probe the gate service's /healthz path."
  }

  assert {
    condition     = azurerm_cdn_frontdoor_profile.main.sku_name == "Standard_AzureFrontDoor"
    error_message = "The design uses Front Door Standard."
  }
}

run "front_door_limits_request_rate" {
  command = plan

  assert {
    condition     = azurerm_cdn_frontdoor_firewall_policy.main.enabled && azurerm_cdn_frontdoor_firewall_policy.main.mode == "Prevention"
    error_message = "The firewall must block, not only log."
  }

  assert {
    condition = anytrue([
      for rule in azurerm_cdn_frontdoor_firewall_policy.main.custom_rule :
      rule.type == "RateLimitRule" && rule.enabled && rule.action == "Block" && rule.rate_limit_threshold == var.rate_limit_requests_per_minute
    ])
    error_message = "The firewall needs an enabled rate limit rule that blocks."
  }
}

run "alerts_go_to_the_given_address" {
  command = plan

  assert {
    condition     = azurerm_monitor_action_group.alerts.email_receiver[0].email_address == var.alert_email
    error_message = "Alerts must go to the address in the alert_email variable."
  }

  assert {
    condition     = one(azurerm_monitor_metric_alert.replication_lag.criteria[*].metric_name) == "physical_replication_delay_in_seconds"
    error_message = "There must be an alert on replication lag."
  }

  assert {
    condition     = one(azurerm_monitor_metric_alert.origin_health.criteria[*].metric_name) == "OriginHealthPercentage"
    error_message = "There must be an alert on Front Door origin health."
  }
}

run "github_signs_in_without_a_stored_key" {
  command = plan

  assert {
    condition     = azurerm_federated_identity_credential.github.subject == "repo:example-org/example-repo:environment:test"
    error_message = "Only the given repository and environment may sign in."
  }

  assert {
    condition     = azurerm_federated_identity_credential.github.issuer == "https://token.actions.githubusercontent.com"
    error_message = "The token issuer must be GitHub Actions."
  }
}
