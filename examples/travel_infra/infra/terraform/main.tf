terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.10" }
  }
  backend "azurerm" {}
}

module "network" {
  source        = "./modules/network"
  name          = "${var.prefix}-vnet"
  address_space = ["10.40.0.0/16"]
}

resource "azurerm_resource_group" "main" {
  name     = "${var.prefix}-rg"
  location = var.location
}

resource "azurerm_log_analytics_workspace" "logs" {
  name                = "${var.prefix}-logs"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  retention_in_days   = 30
}

resource "azurerm_container_app_environment" "env" {
  name                       = "${var.prefix}-cae"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.logs.id
  infrastructure_subnet_id   = module.network.apps_subnet_id
}

resource "azurerm_container_app" "agent" {
  name                         = "${var.prefix}-agent"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  template {
    min_replicas = 1
    max_replicas = var.agent_max_replicas
    container {
      name   = "agent"
      image  = "${azurerm_container_registry.acr.login_server}/travel-agent:${var.image_tag}"
      cpu    = 1.0
      memory = "2Gi"
      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }
      env {
        name  = "REDIS_HOST"
        value = azurerm_redis_cache.cache.hostname
      }
      env {
        name  = "LLM_GATEWAY_URL"
        value = "https://${azurerm_container_app.litellm.ingress[0].fqdn}"
      }
      env {
        name  = "SEARCH_ENDPOINT"
        value = "https://${azurerm_search_service.search.name}.search.windows.net"
      }
    }
  }
  secret {
    name                = "database-url"
    key_vault_secret_id = azurerm_key_vault_secret.db_url.id
    identity            = "System"
  }
  ingress {
    external_enabled = true
    target_port      = 8000
  }
}

resource "azurerm_container_app" "litellm" {
  name                         = "${var.prefix}-litellm"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"
  template {
    container {
      name   = "litellm"
      image  = "ghcr.io/berriai/litellm:main-v1.55.0"
      cpu    = 0.5
      memory = "1Gi"
    }
  }
  ingress {
    external_enabled = false
    target_port      = 4000
  }
}

resource "azurerm_container_registry" "acr" {
  name                = "${replace(var.prefix, "-", "")}acr"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  sku                 = "Standard"
}
