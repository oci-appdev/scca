# Statements about other tenancies (define/endorse) and tenancy-wide reads must sit in the root compartment.

resource "oci_identity_dynamic_group" "function" {
  count          = local.deploy_fn ? 1 : 0
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-collector-fn"
  description    = "The FinOps collector function, and nothing else"
  matching_rule  = "ALL {resource.id = '${oci_functions_function.collector[0].id}'}"
}

resource "oci_identity_policy" "function" {
  count          = local.deploy_fn ? 1 : 0
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-collector-fn"
  description    = "FinOps collector: read cost data, add files to one bucket"
  statements = concat(
    # No overwrite or delete: a replaced file would be ingested twice.
    [
      "Allow dynamic-group ${oci_identity_dynamic_group.function[0].name} to {OBJECT_INSPECT, OBJECT_READ, OBJECT_CREATE} in compartment id ${var.compartment_ocid} where target.bucket.name = '${local.bucket_name}'",
      "Allow dynamic-group ${oci_identity_dynamic_group.function[0].name} to use ons-topics in compartment id ${var.compartment_ocid} where request.permission = 'ONS_TOPIC_PUBLISH'",
    ],
    local.reads_bling ? [] : [
      "Allow dynamic-group ${oci_identity_dynamic_group.function[0].name} to read usage-report in tenancy",
    ],
  )
}

# The define has to sit in the same policy as the endorse that uses it.
resource "oci_identity_policy" "cost_reports" {
  count          = local.deploy_fn && local.reads_bling ? 1 : 0
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-cost-reports"
  description    = "FinOps collector: read this tenancy's Oracle-managed cost reports"
  statements = [
    "Define tenancy usage-report as ${var.usage_report_tenancy_ocid}",
    "Endorse dynamic-group ${oci_identity_dynamic_group.function[0].name} to read objects in tenancy usage-report",
  ]
}

resource "oci_identity_policy" "scheduler" {
  count          = local.deploy_fn && var.schedule_enabled ? 1 : 0
  compartment_id = var.compartment_ocid
  name           = "${var.name_prefix}-scheduler"
  description    = "Lets one schedule invoke functions in this compartment"
  statements = [
    "Allow any-user to manage functions-family in compartment id ${var.compartment_ocid} where all {request.principal.type = 'resourceschedule', request.principal.id = '${oci_resource_scheduler_schedule.daily[0].id}'}",
  ]
}

resource "oci_identity_dynamic_group" "log_analytics" {
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-la-object-rule"
  description    = "Log Analytics object collection rules in the FinOps compartment"
  matching_rule  = "ALL {resource.type = 'loganalyticsobjectcollectionrule', resource.compartment.id = '${var.compartment_ocid}'}"
}

resource "oci_identity_policy" "log_analytics" {
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-la-object-rule"
  description    = "Log Analytics reads the cost bucket through its event rule and stream"
  statements = [
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to read buckets in compartment id ${var.compartment_ocid}",
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to read objects in compartment id ${var.compartment_ocid} where target.bucket.name = '${local.bucket_name}'",
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to manage cloudevents-rules in compartment id ${var.compartment_ocid}",
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to {STREAM_CONSUME} in compartment id ${var.compartment_ocid}",
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to inspect compartments in tenancy",
    "Allow dynamic-group ${oci_identity_dynamic_group.log_analytics.name} to use tag-namespaces in tenancy where all {target.tag-namespace.name = /oracle-tags/}",
  ]
}

resource "oci_identity_policy" "kms" {
  count          = local.use_kms ? 1 : 0
  compartment_id = var.tenancy_ocid
  name           = "${var.name_prefix}-kms"
  description    = "Object Storage and Streaming use one Vault key"
  statements = [
    for service in ["objectstorage-${var.region}", "streaming"] :
    "Allow service ${service} to use keys in compartment id ${coalesce(var.kms_key_compartment_ocid, var.compartment_ocid)} where target.key.id = '${var.kms_key_ocid}'"
  ]
}
