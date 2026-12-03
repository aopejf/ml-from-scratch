# The identity GitHub Actions signs in as.
#
# GitHub proves which repository and environment a job runs in with a
# short-lived token (OIDC), and Azure swaps it for an access token. No client
# secret exists, so there is nothing to store in the repository or to rotate.
#
# The gate and stream worker identities, and their roles, are in the region
# module.

resource "azurerm_user_assigned_identity" "github" {
  name                = "id-${local.name}-github"
  resource_group_name = azurerm_resource_group.shared.name
  location            = azurerm_resource_group.shared.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "github" {
  name                      = "github-${var.github_environment}"
  user_assigned_identity_id = azurerm_user_assigned_identity.github.id
  issuer                    = "https://token.actions.githubusercontent.com"
  audience                  = ["api://AzureADTokenExchange"]

  # Only jobs of this repository that run in this environment match. A pull
  # request from a fork, or a job outside the environment, gets no token.
  subject = "repo:${var.github_repository}:environment:${var.github_environment}"
}

locals {
  # What the deploy workflow needs to apply and destroy this configuration.
  github_subscription_roles = {
    # Create and delete the resources.
    resources = "Contributor"
    # Create the role assignments in this configuration. Contributor cannot.
    roles = "Role Based Access Control Administrator"
    # Create the policy assignments in governance.tf. Contributor cannot.
    policy = "Resource Policy Contributor"
  }
}

resource "azurerm_role_assignment" "github_subscription" {
  for_each = local.github_subscription_roles

  scope                = data.azurerm_subscription.current.id
  role_definition_name = each.value
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
}

# Push the gate image.
resource "azurerm_role_assignment" "github_acr_push" {
  scope                = azurerm_container_registry.main.id
  role_definition_name = "AcrPush"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
}

# Write OPENGATE_SECRET into the vault. Contributor manages the vault itself
# but cannot read or write what is in it.
resource "azurerm_role_assignment" "github_key_vault" {
  scope                = azurerm_key_vault.main.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
}
