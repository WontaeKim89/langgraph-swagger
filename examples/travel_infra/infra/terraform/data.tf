resource "azurerm_postgresql_flexible_server" "db" {
  name                          = "${var.prefix}-pg"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  version                       = "16"
  sku_name                      = var.db_sku
  storage_mb                    = 65536
  public_network_access_enabled = false
  delegated_subnet_id           = module.network.db_subnet_id
}

resource "azurerm_postgresql_flexible_server_database" "app" {
  name      = "travel"
  server_id = azurerm_postgresql_flexible_server.db.id
}

resource "azurerm_redis_cache" "cache" {
  name                = "${var.prefix}-redis"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  capacity            = 1
  family              = "C"
  sku_name            = "Standard"
  minimum_tls_version = "1.2"
}

resource "azurerm_search_service" "search" {
  name                = "${var.prefix}-search"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  sku                 = "basic"
}

resource "azurerm_key_vault" "kv" {
  name                = "${var.prefix}-kv"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  tenant_id           = var.tenant_id
  sku_name            = "standard"
}

resource "azurerm_key_vault_secret" "db_url" {
  name         = "database-url"
  value        = "postgresql://travel:${random_password.db.result}@${azurerm_postgresql_flexible_server.db.fqdn}/travel"
  key_vault_id = azurerm_key_vault.kv.id
}

resource "azurerm_application_insights" "ai" {
  name                = "${var.prefix}-appi"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  workspace_id        = azurerm_log_analytics_workspace.logs.id
  application_type    = "web"
}
