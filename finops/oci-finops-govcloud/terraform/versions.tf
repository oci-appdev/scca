terraform {
  required_version = ">= 1.5"
  required_providers {
    oci = {
      source  = "oracle/oci"
      version = ">= 6.12, < 9"
    }
  }
}

# Auth comes from the usual OCI places (~/.oci/config, OCI_* variables, Cloud Shell, Resource Manager).
# The provider derives the oraclegovcloud.com endpoints from the region.
provider "oci" {
  region = var.region
}
