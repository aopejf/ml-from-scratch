terraform {
  # Mock providers with plan-time overrides in the tests need Terraform 1.11.
  required_version = ">= 1.11.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # State is kept in a storage account that is created by hand before the
  # first run. The account, container and key are passed to `terraform init`
  # with -backend-config, so no account name is written here.
  backend "azurerm" {}
}
