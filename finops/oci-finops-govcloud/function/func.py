"""OCI Functions entry point. Resource principal only: no keys or config files in the image."""
import json
import logging

import oci
from fdk import response

from collector import Collector, Settings, usage_options
from gov_regions import check_region

logging.getLogger().setLevel(logging.INFO)


def usage_query(client, settings):
    models = oci.usage_api.models

    def query(start, end):
        details = models.RequestSummarizedUsagesDetails(
            tenant_id=settings.tenancy_ocid,
            time_usage_started=start,
            time_usage_ended=end,
            granularity="DAILY",
            query_type="COST",
            **usage_options(settings.usage_group_by),
        )
        page = None
        while True:
            kwargs = {"limit": 1000}
            if page:
                kwargs["page"] = page
            reply = client.request_summarized_usages(details, **kwargs)
            yield from reply.data.items or []
            page = reply.next_page
            if not page:
                return

    return query


def handler(ctx, data=None):
    cfg = dict(ctx.Config())
    signer = oci.auth.signers.get_resource_principals_signer()
    region = signer.region
    tenant = signer.tenancy_id
    check_region(region, tenant or "")
    if cfg.get("TENANCY_OCID", tenant) != tenant or cfg.get("HOME_REGION", region) != region:
        raise ValueError("Deploy copyusagereport in the configured tenancy and home region")
    settings = Settings.from_config(cfg, tenancy_ocid=tenant)
    options = {"signer": signer, "retry_strategy": oci.retry.DEFAULT_RETRY_STRATEGY}
    home = {"region": region}
    store = oci.object_storage.ObjectStorageClient(home, **options)
    query = None
    if settings.cost_source == "usage_api":
        query = usage_query(oci.usage_api.UsageapiClient(home, **options), settings)
    result = Collector(settings, source_store=store, dest_store=store, usage_query=query).run()
    summary = json.dumps(result.as_dict())
    logging.getLogger("finops").info("result %s", summary)
    # Exceptions are left to propagate, so a failed run counts as a failed invocation.
    return response.Response(ctx, response_data=summary, headers={"Content-Type": "application/json"})
