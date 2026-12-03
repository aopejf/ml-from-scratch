provider "azurerm" {
  # The subscription comes from the ARM_SUBSCRIPTION_ID environment variable,
  # so no subscription id is written in this repository.

  # The raw events storage account refuses shared keys, so the provider has to
  # use Entra ID for storage too.
  storage_use_azuread = true

  features {
    key_vault {
      # The vault has purge protection, so a destroyed vault cannot be purged.
      # It stays soft-deleted and the next apply recovers it under the same name.
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
  }
}
