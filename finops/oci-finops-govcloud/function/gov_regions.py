"""Regions, realm keys and short names for this single-tenancy workflow."""
GOV_REGIONS = {
    "us-langley-1": "oc2", "us-luke-1": "oc2",
    "us-gov-ashburn-1": "oc3", "us-gov-chicago-1": "oc3", "us-gov-phoenix-1": "oc3",
}
REGION_KEYS = {
    "us-langley-1": "lfi", "us-luke-1": "luf",
    "us-gov-ashburn-1": "ric", "us-gov-chicago-1": "pia", "us-gov-phoenix-1": "tus",
}


def check_region(region, tenancy):
    realm = GOV_REGIONS.get(region)
    if not realm or not tenancy.startswith(f"ocid1.tenancy.{realm}..") or not tenancy.split(".")[-1]:
        raise ValueError("Expected a government region and matching OC2 or OC3 tenancy")
    return realm
