#!/usr/bin/env bash
# Run the collector once, now. Safe to repeat: loaded files are skipped.
#   scripts/invoke.sh <function-ocid>
set -euo pipefail
if [[ $# -ne 1 ]]; then
  echo "usage: $0 <function-ocid>" >&2
  exit 2
fi
oci fn function invoke --function-id "$1" --file - --body ''
