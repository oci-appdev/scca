data "oci_objectstorage_namespace" "this" {
  compartment_id = var.tenancy_ocid
}

data "oci_identity_region_subscriptions" "this" {
  tenancy_id = var.tenancy_ocid
}

locals {
  realm       = startswith(var.region, "us-gov-") ? "oc3" : "oc2"
  home_region = one([for r in data.oci_identity_region_subscriptions.this.region_subscriptions : r.region_name if r.is_home_region])
  namespace   = data.oci_objectstorage_namespace.this.namespace
  bucket_name = "${var.name_prefix}-cost-reports"
  deploy_fn   = var.function_image != ""
  use_kms     = var.kms_key_ocid != ""
  reads_bling = var.cost_source != "usage_api"
  ocir_host   = "ocir.${var.region}.oci.oraclegovcloud.com"
}

# ---- storage -------------------------------------------------------------------------------
resource "oci_objectstorage_bucket" "reports" {
  compartment_id        = var.compartment_ocid
  namespace             = local.namespace
  name                  = local.bucket_name
  access_type           = "NoPublicAccess"
  versioning            = "Enabled"
  object_events_enabled = true # off by default; without it Log Analytics never hears about new files
  kms_key_id            = local.use_kms ? var.kms_key_ocid : null
  freeform_tags         = var.freeform_tags
  depends_on            = [oci_identity_policy.kms]

  lifecycle {
    precondition {
      condition     = local.home_region == var.region
      error_message = "Deploy in the tenancy home region (${local.home_region}). The function has no internet route, and a service gateway only reaches its own region."
    }
    precondition {
      condition     = !local.reads_bling || startswith(var.usage_report_tenancy_ocid, "ocid1.tenancy.${local.realm}..")
      error_message = "cost_source focus/cost_csv needs a usage_report_tenancy_ocid from your own realm (${local.realm})."
    }
    precondition {
      condition     = split(".", var.tenancy_ocid)[2] == local.realm
      error_message = "tenancy_ocid and region belong to different realms."
    }
  }
}

resource "oci_artifacts_container_repository" "collector" {
  compartment_id = var.compartment_ocid
  display_name   = "${var.name_prefix}/collector"
  is_public      = false
  is_immutable   = true
}

# ---- function ------------------------------------------------------------------------------
resource "oci_functions_application" "this" {
  compartment_id             = var.compartment_ocid
  display_name               = "${var.name_prefix}-app"
  shape                      = "GENERIC_X86"
  subnet_ids                 = [local.subnet_id]
  network_security_group_ids = local.create_network ? [oci_core_network_security_group.fn[0].id] : []
  freeform_tags              = var.freeform_tags

  lifecycle {
    precondition {
      condition     = local.create_network || try(data.oci_core_subnet.existing[0].prohibit_public_ip_on_vnic, false)
      error_message = "subnet_ocid must be a private subnet."
    }
  }
}

resource "oci_functions_function" "collector" {
  count                            = local.deploy_fn ? 1 : 0
  application_id                   = oci_functions_application.this.id
  display_name                     = "${var.name_prefix}-collector"
  memory_in_mbs                    = 2048
  timeout_in_seconds               = 300
  detached_mode_timeout_in_seconds = 900
  freeform_tags                    = var.freeform_tags

  source_details {
    source_type = "CONTAINER_IMAGE"
    image       = var.function_image
  }

  config = {
    COST_SOURCE      = var.cost_source
    TENANCY_OCID     = var.tenancy_ocid
    TENANCY_NAME     = var.tenancy_name
    HOME_REGION      = var.region
    DEST_NAMESPACE   = local.namespace
    DEST_BUCKET      = oci_objectstorage_bucket.reports.name
    LOOKBACK_DAYS    = tostring(var.lookback_days)
    REPORT_NAMESPACE = var.report_namespace
  }

  # Scheduled runs are detached, so this is the only place a failure would surface.
  failure_destination {
    kind     = "NOTIFICATION"
    topic_id = oci_ons_notification_topic.alerts.id
  }

  lifecycle {
    precondition {
      condition     = startswith(var.function_image, "${local.ocir_host}/")
      error_message = "function_image must come from this region's registry (${local.ocir_host})."
    }
  }
}

resource "oci_resource_scheduler_schedule" "daily" {
  count              = local.deploy_fn && var.schedule_enabled ? 1 : 0
  compartment_id     = var.compartment_ocid
  display_name       = "${var.name_prefix}-collector-daily"
  action             = "START_RESOURCE"
  recurrence_type    = "CRON"
  recurrence_details = var.schedule_cron
  freeform_tags      = var.freeform_tags
  resources {
    id = oci_functions_function.collector[0].id
  }
}

# ---- Log Analytics -------------------------------------------------------------------------
resource "oci_streaming_stream_pool" "this" {
  compartment_id = var.compartment_ocid
  name           = "${var.name_prefix}-pool"
  freeform_tags  = var.freeform_tags
  depends_on     = [oci_identity_policy.kms]
  dynamic "custom_encryption_key" {
    for_each = local.use_kms ? [1] : []
    content {
      kms_key_id = var.kms_key_ocid
    }
  }
}

resource "oci_streaming_stream" "objects" {
  name               = "${var.name_prefix}-objects"
  partitions         = 1
  retention_in_hours = 168
  stream_pool_id     = oci_streaming_stream_pool.this.id
  freeform_tags      = var.freeform_tags
}

resource "oci_log_analytics_log_analytics_log_group" "this" {
  compartment_id = var.compartment_ocid
  namespace      = local.namespace
  display_name   = "${var.name_prefix}-costs"
  description    = "OCI cost and usage records"
  freeform_tags  = var.freeform_tags
}

resource "oci_log_analytics_log_analytics_import_custom_content" "focus" {
  count                      = var.import_content ? 1 : 0
  namespace                  = local.namespace
  import_custom_content_file = "${path.module}/../content/FOCUS_OCI_GOV.zip"
  is_overwrite               = true
}

resource "oci_log_analytics_log_analytics_object_collection_rule" "focus" {
  compartment_id      = var.compartment_ocid
  namespace           = local.namespace
  name                = "${var.name_prefix}FocusObjectRule"
  description         = "Loads each new cost file into Log Analytics"
  os_namespace        = local.namespace
  os_bucket_name      = oci_objectstorage_bucket.reports.name
  object_name_filters = ["finops/*"]
  collection_type     = "LIVE"
  log_type            = "LOG"
  log_source_name     = "FOCUS_OCI"
  log_group_id        = oci_log_analytics_log_analytics_log_group.this.id
  stream_id           = oci_streaming_stream.objects.id
  timezone            = "UTC"
  is_enabled          = true
  freeform_tags       = var.freeform_tags
  depends_on = [
    oci_log_analytics_log_analytics_import_custom_content.focus,
    oci_identity_policy.log_analytics,
  ]
}

resource "oci_management_dashboard_management_dashboards_import" "finops" {
  count                                  = var.import_content ? 1 : 0
  override_same_name                     = "true"
  override_dashboard_compartment_ocid    = var.compartment_ocid
  override_saved_search_compartment_ocid = var.compartment_ocid
  import_details = templatefile("${path.module}/../content/dashboard.template.json", {
    compartment_ocid = var.compartment_ocid
    tenancy_ocid     = var.tenancy_ocid
    region           = var.region
    realm            = local.realm
  })
  depends_on = [oci_log_analytics_log_analytics_import_custom_content.focus]
}
