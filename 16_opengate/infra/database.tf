# PostgreSQL: a primary in region A and a read replica in region B.
#
# Azure does not promote the replica when region A fails. Front Door moves the
# traffic by itself, and the failover workflow has to promote the replica. The
# outputs postgres_replica_name and postgres_replica_resource_group tell the
# workflow which server that is.

resource "azurerm_postgresql_flexible_server" "primary" {
  name                = "psql-${local.name}-a-${local.suffix}"
  resource_group_name = module.region_a.resource_group_name
  location            = var.region_a
  version             = var.postgres_version
  tags                = local.tags

  # General Purpose, 2 cores. Read replicas are not supported on the cheaper
  # Burstable tier.
  sku_name              = var.postgres_sku
  storage_mb            = var.postgres_storage_mb
  backup_retention_days = 7

  # No public address. The only way in is the private endpoint below.
  public_network_access_enabled = false

  # Sign-in with Entra ID only. With password sign-in off there is no
  # administrator password to set, store or leak.
  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = data.azurerm_client_config.current.tenant_id
  }

  lifecycle {
    # Azure picks the availability zone. Without this, Terraform would show a
    # change on every plan.
    ignore_changes = [zone]
  }
}

resource "azurerm_postgresql_flexible_server_database" "opengate" {
  name      = var.database_name
  server_id = azurerm_postgresql_flexible_server.primary.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

# The deploy identity is the database administrator, so a workflow can create
# the database roles for the gate services' managed identities. Those roles
# are made with SQL and cannot be made here.
resource "azurerm_postgresql_flexible_server_active_directory_administrator" "github" {
  server_name         = azurerm_postgresql_flexible_server.primary.name
  resource_group_name = azurerm_postgresql_flexible_server.primary.resource_group_name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  object_id           = azurerm_user_assigned_identity.github.principal_id
  principal_name      = azurerm_user_assigned_identity.github.name
  principal_type      = "ServicePrincipal"
}

resource "azurerm_private_endpoint" "postgres_primary" {
  name                = "pe-${local.name}-a-postgres"
  resource_group_name = module.region_a.resource_group_name
  location            = module.region_a.location
  subnet_id           = module.region_a.private_endpoint_subnet_id
  tags                = local.tags

  private_service_connection {
    name                           = "postgres"
    private_connection_resource_id = azurerm_postgresql_flexible_server.primary.id
    subresource_names              = ["postgresqlServer"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.private_link["postgres"].id]
  }
}

resource "azurerm_postgresql_flexible_server" "replica" {
  name                = "psql-${local.name}-b-${local.suffix}"
  resource_group_name = module.region_b.resource_group_name
  location            = var.region_b
  tags                = local.tags

  create_mode      = "Replica"
  source_server_id = azurerm_postgresql_flexible_server.primary.id

  # Same size as the primary. Azure requires that before it will swap the two
  # servers, and a replica may never be smaller than its primary.
  sku_name   = var.postgres_sku
  storage_mb = var.postgres_storage_mb

  # Azure manages a replica's settings separately from the primary's, so the
  # network and sign-in settings are repeated here. After a promotion this
  # server is the only database.
  public_network_access_enabled = false

  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = data.azurerm_client_config.current.tenant_id
  }

  lifecycle {
    ignore_changes = [zone]
  }

  # The primary is busy while a replica is being made and refuses other
  # changes, so everything else on the primary goes first.
  depends_on = [
    azurerm_postgresql_flexible_server_database.opengate,
    azurerm_postgresql_flexible_server_active_directory_administrator.github,
    azurerm_private_endpoint.postgres_primary,
  ]
}

# The replica has its own endpoint in region B's network, so the gate service
# there can reach it while region A is down.
resource "azurerm_private_endpoint" "postgres_replica" {
  name                = "pe-${local.name}-b-postgres"
  resource_group_name = module.region_b.resource_group_name
  location            = module.region_b.location
  subnet_id           = module.region_b.private_endpoint_subnet_id
  tags                = local.tags

  private_service_connection {
    name                           = "postgres"
    private_connection_resource_id = azurerm_postgresql_flexible_server.replica.id
    subresource_names              = ["postgresqlServer"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.private_link["postgres"].id]
  }
}
