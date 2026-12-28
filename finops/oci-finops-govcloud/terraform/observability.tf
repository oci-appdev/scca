resource "oci_ons_notification_topic" "alerts" {
  compartment_id = var.compartment_ocid
  name           = "${var.name_prefix}-alerts"
  freeform_tags  = var.freeform_tags
}

resource "oci_ons_subscription" "email" {
  for_each       = toset(var.alert_emails)
  compartment_id = var.compartment_ocid
  topic_id       = oci_ons_notification_topic.alerts.id
  protocol       = "EMAIL"
  endpoint       = each.value
}

# Failures reach the topic through the function's failure_destination. This catches silence.
resource "oci_monitoring_alarm" "no_runs" {
  count                 = local.deploy_fn ? 1 : 0
  compartment_id        = var.compartment_ocid
  metric_compartment_id = var.compartment_ocid
  display_name          = "${var.name_prefix}-collector-not-running"
  namespace             = "oci_faas"
  query                 = "FunctionInvocationCount[1h]{resourceId = \"${oci_functions_function.collector[0].id}\"}.absent(2d)"
  severity              = "WARNING"
  body                  = "The FinOps collector has not run for two days, so cost dashboards are going stale."
  destinations          = [oci_ons_notification_topic.alerts.id]
  is_enabled            = true
  freeform_tags         = var.freeform_tags
}

resource "oci_logging_log_group" "this" {
  compartment_id = var.compartment_ocid
  display_name   = "${var.name_prefix}-service-logs"
  freeform_tags  = var.freeform_tags
}

resource "oci_logging_log" "service" {
  for_each = {
    function     = { service = "functions", category = "invoke", resource = oci_functions_application.this.id }
    bucket_read  = { service = "objectstorage", category = "read", resource = oci_objectstorage_bucket.reports.name }
    bucket_write = { service = "objectstorage", category = "write", resource = oci_objectstorage_bucket.reports.name }
  }
  display_name       = "${var.name_prefix}-${replace(each.key, "_", "-")}"
  log_group_id       = oci_logging_log_group.this.id
  log_type           = "SERVICE"
  is_enabled         = true
  retention_duration = var.log_retention_days
  freeform_tags      = var.freeform_tags
  configuration {
    compartment_id = var.compartment_ocid
    source {
      source_type = "OCISERVICE"
      service     = each.value.service
      resource    = each.value.resource
      category    = each.value.category
    }
  }
}

resource "oci_budget_budget" "monthly" {
  count          = var.monthly_budget_usd > 0 ? 1 : 0
  compartment_id = var.tenancy_ocid
  display_name   = "${var.name_prefix}-monthly"
  amount         = var.monthly_budget_usd
  reset_period   = "MONTHLY"
  target_type    = "COMPARTMENT"
  targets        = [var.tenancy_ocid]
  freeform_tags  = var.freeform_tags
}

resource "oci_budget_alert_rule" "monthly" {
  for_each       = var.monthly_budget_usd > 0 ? { ACTUAL = 80, FORECAST = 100 } : {}
  budget_id      = oci_budget_budget.monthly[0].id
  display_name   = "${var.name_prefix}-${lower(each.key)}-${each.value}pct"
  type           = each.key
  threshold      = each.value
  threshold_type = "PERCENTAGE"
  recipients     = length(var.alert_emails) > 0 ? join(",", var.alert_emails) : null
  message        = "OCI spend alert: ${lower(each.key)} spend passed ${each.value}% of the monthly budget."
}
