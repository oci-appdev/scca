#!/usr/bin/env bash
# Run the collector once, now. Safe to repeat: loaded files are skipped.
#   scripts/invoke.sh <function-ocid>
set -euo pipefail
if [[ $# -ne 1 ]]; then
  echo "usage: $0 <function-ocid>" >&2
  exit 2
fi
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
python3 - "$root/function" "${REGION:-}" "$1" <<'CHECK'
import sys
sys.path.insert(0, sys.argv[1])
from gov_regions import GOV_REGIONS, REGION_KEYS
region, ocid = sys.argv[2:]
fields = ocid.split(".", 4)
if (region not in GOV_REGIONS or len(fields) != 5 or not fields[4]
        or fields[:3] != ["ocid1", "fnfunc", GOV_REGIONS[region]]
        or fields[3].lower() not in (region, REGION_KEYS[region])):
    sys.exit("Set REGION to the government region matching the function OCID")
CHECK
oci fn function invoke --region "$REGION" --function-id "$1" --file - --body '{}' --read-timeout 330
