#!/usr/bin/env bash
# SCCA v1.4 Step 8a check 1: exact root policy objects and statements.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 ]] || { echo 'Usage: check-approved-policies.sh INVENTORY_DIR APPROVED_JSON_DIR' >&2; exit 2; }
INV=$1; APPROVED=$2
[[ -f $INV/SCAN_COMPLETE && -f $INV/tenancy.txt && -f $INV/policy-objects.tsv && -f $INV/policies.tsv && -d $APPROVED ]]
ROOT=$(cat "$INV/tenancy.txt")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
: > "$TMP/objects"; : > "$TMP/statements"
for pair in 'a:Auditors-A-SCCA-Inventory' 'b:Auditors-B-Tenancy-IAM-Audit' 'c:Auditors-C-SCCA-Configuration' 'd:Auditors-D-Security-Evidence'; do
  key=${pair%%:*}; name=${pair#*:}; file="$APPROVED/policy-$key.json"
  # Missing optional file means policy not authorized; A and C are baseline.
  if [[ ! -f $file ]]; then [[ $key == b || $key == d ]] || { echo "Missing $file" >&2; exit 2; }; continue; fi
  jq -es 'length==1 and (.[0]|type=="array" and length>0 and all(.[]; type=="string" and length>0))' "$file" >/dev/null
  printf '%s\t%s\n' "$ROOT" "$name" >> "$TMP/objects"
  jq -r --arg c "$ROOT" --arg n "$name" '.[] | [$c,$n,.] | @tsv' "$file" >> "$TMP/statements"
done
# Exact names, not a permissive prefix; include all lookalike policy objects for review.
awk -F '\t' 'tolower($2) ~ /^auditors-[a-d]-/' "$INV/policy-objects.tsv" | sort > "$TMP/deployed-objects"
awk -F '\t' 'tolower($2) ~ /^auditors-[a-d]-/' "$INV/policies.tsv" | sort > "$TMP/deployed-statements"
sort -o "$TMP/objects" "$TMP/objects"; sort -o "$TMP/statements" "$TMP/statements"
diff -u "$TMP/objects" "$TMP/deployed-objects"
diff -u "$TMP/statements" "$TMP/deployed-statements"
