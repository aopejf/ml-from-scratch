# Budget

locals {
  # Percent of the monthly budget at which an email is sent.
  budget_alert_percentages = [50, 80, 100]

  # Resource groups that Azure creates by itself, where Terraform cannot make
  # sure the tag is there at the moment the policy checks. The tag policy
  # leaves them alone so it cannot block the resources they belong to.
  untagged_platform_resource_groups = [
    module.region_a.container_apps_managed_resource_group_name,
    module.region_b.container_apps_managed_resource_group_name,
    "NetworkWatcherRG",
  ]
}

resource "azurerm_consumption_budget_subscription" "main" {
  name            = "budget-${local.name}"
  subscription_id = data.azurerm_subscription.current.id
  amount          = var.monthly_budget
  time_grain      = "Monthly"

  # A new monthly budget has to start on the first day of the current month.
  # After creation the date is left alone, or the budget would be replaced
  # every month.
  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  dynamic "notification" {
    for_each = local.budget_alert_percentages

    content {
      threshold      = notification.value
      threshold_type = "Actual"
      operator       = "GreaterThan"
      contact_emails = [var.alert_email]
    }
  }

  lifecycle {
    ignore_changes = [time_period]
  }
}

# Policy
#
# The definitions are Azure's built-in ones. Their ids are the same in every
# subscription.

locals {
  policy_definitions = {
    allowed_locations                 = "/providers/Microsoft.Authorization/policyDefinitions/e56962a6-4747-49cd-b67b-bf8b01975c4c"
    allowed_locations_resource_groups = "/providers/Microsoft.Authorization/policyDefinitions/e765b5de-1225-4ba3-bd56-1ac6695af988"
    require_tag_on_resource_groups    = "/providers/Microsoft.Authorization/policyDefinitions/96670d01-0a4d-4649-9c89-2d3abc0a5025"
  }
}

# A resource in any other region is refused, so a typing mistake cannot start
# a bill somewhere nobody is looking. Resources with the location "global",
# such as Front Door, are exempt in the definition itself.
resource "azurerm_subscription_policy_assignment" "allowed_locations" {
  name                 = "${local.name}-allowed-locations"
  display_name         = "Resources only in ${var.region_a} and ${var.region_b}"
  subscription_id      = data.azurerm_subscription.current.id
  policy_definition_id = local.policy_definitions.allowed_locations

  parameters = jsonencode({
    listOfAllowedLocations = { value = [var.region_a, var.region_b] }
  })
}

resource "azurerm_subscription_policy_assignment" "allowed_locations_resource_groups" {
  name                 = "${local.name}-allowed-rg-locations"
  display_name         = "Resource groups only in ${var.region_a} and ${var.region_b}"
  subscription_id      = data.azurerm_subscription.current.id
  policy_definition_id = local.policy_definitions.allowed_locations_resource_groups

  parameters = jsonencode({
    listOfAllowedLocations = { value = [var.region_a, var.region_b] }
  })
}

# A resource group without the tag is refused, so every cost on the bill can
# be traced to a project.
resource "azurerm_subscription_policy_assignment" "require_tag" {
  name                 = "${local.name}-require-tag"
  display_name         = "Resource groups must have the ${local.required_tag} tag"
  subscription_id      = data.azurerm_subscription.current.id
  policy_definition_id = local.policy_definitions.require_tag_on_resource_groups

  parameters = jsonencode({
    tagName = { value = local.required_tag }
  })

  not_scopes = [
    for name in local.untagged_platform_resource_groups :
    "${data.azurerm_subscription.current.id}/resourceGroups/${name}"
  ]
}
