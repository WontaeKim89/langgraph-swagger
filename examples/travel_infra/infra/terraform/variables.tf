variable "prefix" { default = "travel-dev" }
variable "location" { default = "koreacentral" }
variable "tenant_id" {}
variable "image_tag" { default = "latest" }
variable "agent_max_replicas" { default = 3 }
variable "db_sku" { default = "GP_Standard_D2ds_v5" }
