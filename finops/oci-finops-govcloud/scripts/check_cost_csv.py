"""Check the newest eligible Oracle cost CSV. Read-only in OCI, private temporary files locally."""
import argparse
import sys
import tempfile
from datetime import timedelta, timezone
from pathlib import Path

from preflight import add_auth_arguments, connect
from collector import Collector, Settings
from focus_schema import CostCsvMapper, SchemaError
from gov_regions import check_region


def inspect_report(store, tenancy, namespace, now=None, show_total=False):
    cfg = Settings(cost_source="cost_csv", tenancy_ocid=tenancy, report_namespace=namespace,
                   dest_namespace="", dest_bucket="")
    reader = Collector(cfg, store, None, now=now)
    cutoff = reader.now - timedelta(hours=cfg.min_age_hours)
    selected = None
    eligible = recent = 0
    for obj, _ in reader._candidates():
        if not obj.name.endswith((".csv", ".csv.gz")):
            continue
        recent += 1
        if (obj.time_modified or obj.time_created) <= cutoff:
            eligible += 1
            if selected is None or selected.time_created < obj.time_created:
                selected = obj

    print(f"CSV files created in {cfg.lookback_days} days: {recent}, eligible: {eligible}")
    if selected is None:
        print("WAIT: recent files are still settling." if recent else "STOP: no recent CSV. Check report dates.")
        return 2

    print("Selected creation (UTC):", selected.time_created.astimezone(timezone.utc).isoformat())
    if not selected.etag:
        print("STOP: cannot verify the selected version without an ETag.")
        return 1
    with tempfile.TemporaryDirectory(prefix="cost-check-") as folder:
        raw = Path(folder) / "input"
        converted = Path(folder) / "output.gz"
        response = store.get_object(namespace, tenancy, selected.name, if_match=selected.etag)
        with raw.open("wb") as handle:
            for chunk in response.data.raw.stream(1024 * 1024, decode_content=False):
                handle.write(chunk)
        rows, total, _ = reader._convert(raw, converted, CostCsvMapper)
    if not rows:
        print("STOP: header only. No data rows converted.")
        return 1
    print(f"PASS: rows converted locally = {rows}")
    if show_total:
        print(f"Private check only, sum of cost/myCost across all rows: {total:f}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_auth_arguments(parser)
    parser.add_argument("--show-total", action="store_true", help="Print a sensitive cost sum to this terminal")
    args = parser.parse_args()
    try:
        import oci
        config, extra = connect(args)
        region, tenancy = config["region"], config["tenancy"]
        check_region(region, tenancy)
        subs = oci.identity.IdentityClient(config, **extra).list_region_subscriptions(tenancy).data
        if not any(s.is_home_region and s.region_name == region for s in subs):
            print("STOP: use the confirmed tenancy home region.")
            return 1
        store = oci.object_storage.ObjectStorageClient(config, **extra)
        return inspect_report(store, tenancy, args.report_namespace, show_total=args.show_total)
    except SchemaError as error:
        # Invalid amounts and dates may contain report contents.
        reason = str(error).partition(":")[0]
        print("STOP: SchemaError:", reason)
    except Exception as error:
        print("STOP:", type(error).__name__, getattr(error, "status", ""), getattr(error, "code", ""))
    return 1


if __name__ == "__main__":
    sys.exit(main())
