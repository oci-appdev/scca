"""OCI Functions entry point. Resource principal only: no keys or config files in the image."""
import json
import logging

import oci
from fdk import response

from collector import Collector, Settings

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
            group_by=list(settings.usage_group_by),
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
    settings = Settings.from_config(cfg, tenancy_ocid=getattr(signer, "tenancy_id", ""))
    # Oracle keeps the reports, and the Usage API, in the tenancy's home region.
    options = {"signer": signer, "retry_strategy": oci.retry.DEFAULT_RETRY_STRATEGY}
    home = {"region": cfg.get("HOME_REGION") or signer.region}
    result = Collector(
        settings,
        source_store=oci.object_storage.ObjectStorageClient(home, **options),
        dest_store=oci.object_storage.ObjectStorageClient({"region": signer.region}, **options),
        usage_query=usage_query(oci.usage_api.UsageapiClient(home, **options), settings),
    ).run()
    summary = json.dumps(result.as_dict())
    logging.getLogger("finops").info("result %s", summary)
    # Exceptions are left to propagate, so a failed run counts as a failed invocation.
    return response.Response(ctx, response_data=summary, headers={"Content-Type": "application/json"})
