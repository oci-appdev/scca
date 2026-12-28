# A private subnet whose only route is the service gateway: no internet or NAT gateway.
locals {
  create_network = var.subnet_ocid == ""
  subnet_id      = local.create_network ? oci_core_subnet.fn[0].id : var.subnet_ocid
  osn            = one(data.oci_core_services.all.services)
}

data "oci_core_subnet" "existing" {
  count     = local.create_network ? 0 : 1
  subnet_id = var.subnet_ocid
}

data "oci_core_services" "all" {
  filter {
    name   = "name"
    values = ["All .* Services In Oracle Services Network"]
    regex  = true
  }
}

resource "oci_core_vcn" "this" {
  count          = local.create_network ? 1 : 0
  compartment_id = var.compartment_ocid
  cidr_blocks    = [var.vcn_cidr]
  display_name   = "${var.name_prefix}-vcn"
  dns_label      = var.name_prefix
  freeform_tags  = var.freeform_tags
}

resource "oci_core_service_gateway" "this" {
  count          = local.create_network ? 1 : 0
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this[0].id
  display_name   = "${var.name_prefix}-sgw"
  freeform_tags  = var.freeform_tags
  services {
    service_id = local.osn.id
  }
}

resource "oci_core_route_table" "fn" {
  count          = local.create_network ? 1 : 0
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this[0].id
  display_name   = "${var.name_prefix}-osn-only"
  freeform_tags  = var.freeform_tags
  route_rules {
    destination       = local.osn.cidr_block
    destination_type  = "SERVICE_CIDR_BLOCK"
    network_entity_id = oci_core_service_gateway.this[0].id
  }
}

# No rules at all: the NSG below is the only thing that opens a path.
resource "oci_core_security_list" "empty" {
  count          = local.create_network ? 1 : 0
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this[0].id
  display_name   = "${var.name_prefix}-empty"
  freeform_tags  = var.freeform_tags
}

resource "oci_core_subnet" "fn" {
  count                      = local.create_network ? 1 : 0
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.this[0].id
  cidr_block                 = cidrsubnet(var.vcn_cidr, 2, 0)
  display_name               = "${var.name_prefix}-fn"
  dns_label                  = "fn"
  prohibit_public_ip_on_vnic = true
  route_table_id             = oci_core_route_table.fn[0].id
  security_list_ids          = [oci_core_security_list.empty[0].id]
  freeform_tags              = var.freeform_tags
}

resource "oci_core_network_security_group" "fn" {
  count          = local.create_network ? 1 : 0
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.this[0].id
  display_name   = "${var.name_prefix}-fn"
  freeform_tags  = var.freeform_tags
}

resource "oci_core_network_security_group_security_rule" "https_to_osn" {
  count                     = local.create_network ? 1 : 0
  network_security_group_id = oci_core_network_security_group.fn[0].id
  direction                 = "EGRESS"
  protocol                  = "6"
  destination               = local.osn.cidr_block
  destination_type          = "SERVICE_CIDR_BLOCK"
  description               = "HTTPS to Oracle Services Network"
  tcp_options {
    destination_port_range {
      min = 443
      max = 443
    }
  }
}
