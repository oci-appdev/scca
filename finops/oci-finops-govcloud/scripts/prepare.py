"""Prepare the two OCI imports offline. No credentials or cloud calls."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "function"))
from gov_regions import GOV_REGIONS, REGION_KEYS, check_region


def prepare(region, tenancy, compartment, namespace, log_group, stream):
    realm = check_region(region, tenancy)
    for kind, ocid in (("tenancy", tenancy), ("compartment", compartment),
                       ("loganalyticsloggroup", log_group), ("stream", stream)):
        fields = ocid.split(".", 4)
        regional = kind in ("loganalyticsloggroup", "stream")
        locations = (region, REGION_KEYS[region]) if regional else ("",)
        if (len(fields) != 5 or fields[:3] != ["ocid1", kind, realm]
                or fields[3].lower() not in locations or not re.fullmatch(r"[A-Za-z0-9_-]+", fields[4])):
            raise ValueError(f"Check the {kind} OCID for {realm} / {region}")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", namespace):
        raise ValueError("Use the destination bucket namespace")
    values = dict(region=region, realm=realm, tenancy_ocid=tenancy,
                  compartment_ocid=compartment, namespace=namespace, log_group=log_group, stream=stream)

    def render(name):
        raw = (ROOT / "src" / (name + ".template.json")).read_text(encoding="utf-8")
        # Keep OCI's $(dashboard.params...) expressions intact.
        raw = re.sub(r"\$\{(\w+)\}", lambda m: values[m[1]], raw)
        if "${" in raw or ".oc1." in raw:
            raise ValueError("Unresolved variable or commercial OCID in " + name)
        return json.loads(raw)

    dashboard = render("FinOps_final")
    board = dashboard["dashboards"][0]
    if sorted(t["savedSearchId"] for t in board["tiles"]) != sorted(s["id"] for s in board["savedSearches"]):
        raise ValueError("Dashboard references do not match the included searches")
    return {"createFocusObjectRule.json": render("createFocusObjectRule"), "FinOps_final.json": dashboard}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--region", choices=GOV_REGIONS, required=True)
    for key in ("tenancy", "compartment", "namespace", "log-group", "stream"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    try:
        files = prepare(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    target = ROOT / "generated" / args.region
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, doc in files.items():
        path = target / name
        path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        print(path)


if __name__ == "__main__":
    main()
