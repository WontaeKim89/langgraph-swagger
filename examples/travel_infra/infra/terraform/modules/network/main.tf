variable "name" {}
variable "address_space" {}

resource "azurerm_virtual_network" "this" {
  name          = var.name
  address_space = var.address_space
}

output "apps_subnet_id" { value = "${azurerm_virtual_network.this.id}/subnets/apps" }
output "db_subnet_id" { value = "${azurerm_virtual_network.this.id}/subnets/db" }
