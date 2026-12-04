#!/usr/bin/env bash
# SCCA runbook v1.7 Step 8a check 1: exact root policy object and statements for OCI-Auditors-ReadOnly.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 ]] || { echo 'Usage: check-approved-policies.sh INVENTORY_DIR APPROVED_JSON_DIR' >&2; exit 2; }
INV=$1; APPROVED=$2
NAME='OCI-Auditors-ReadOnly'; FILE="$APPROVED/oci-auditors-readonly.json"
[[ -f $INV/SCAN_COMPLETE && -f $INV/tenancy.txt && -f $INV/policy-objects.tsv && -f $INV/policies.tsv && -d $APPROVED ]]
[[ -f $FILE ]] || { echo "Missing $FILE" >&2; exit 2; }
ROOT=$(cat "$INV/tenancy.txt")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
jq -es 'length==1 and (.[0]|type=="array" and length>0 and all(.[]; type=="string" and length>0))' "$FILE" >/dev/null
printf '%s\t%s\n' "$ROOT" "$NAME" > "$TMP/objects"
jq -r --arg c "$ROOT" --arg n "$NAME" '.[] | [$c,$n,.] | @tsv' "$FILE" | sort > "$TMP/statements"
# Include lookalike names (any OCI-Auditors* policy in any compartment) and leftover
# v1.6 Auditors-A..D policies, so either one makes the comparison fail.
PAT='^(oci-auditors|auditors-[a-d]-)'
awk -F '\t' -v p="$PAT" 'tolower($2) ~ p' "$INV/policy-objects.tsv" | sort > "$TMP/deployed-objects"
awk -F '\t' -v p="$PAT" 'tolower($2) ~ p' "$INV/policies.tsv" | sort > "$TMP/deployed-statements"
diff -u "$TMP/objects" "$TMP/deployed-objects"
diff -u "$TMP/statements" "$TMP/deployed-statements"
