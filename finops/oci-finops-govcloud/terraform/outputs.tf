output "push_image_to" {
  value = "${local.ocir_host}/${local.namespace}/${oci_artifacts_container_repository.collector.display_name}"
}

output "function_ocid" {
  value = local.deploy_fn ? oci_functions_function.collector[0].id : "not deployed yet: push the image, set function_image, apply again"
}

output "bucket" {
  value = "${local.namespace}/${oci_objectstorage_bucket.reports.name}"
}
