#!/usr/bin/env bash
# SCCA runbook v1.7 Step 8a check 2: literal name/OCID detection outside the exact root policy.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 ]] || { echo 'Usage: check-extra-auditor-grants.sh INVENTORY_DIR DOMAIN_OCID GROUP_OCIDS.txt' >&2; exit 2; }
INV=$1; DOMAIN=$2; GROUPS_FILE=$3
[[ -f $INV/SCAN_COMPLETE && -f $INV/tenancy.txt && -f $INV/policies.tsv && -s $GROUPS_FILE ]]
[[ $DOMAIN =~ ^ocid1\.domain\.[a-zA-Z0-9._-]+$ ]]
ROOT=$(cat "$INV/tenancy.txt")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
# Input must contain the OCI_Auditors group OCID (and any other auditor group OCIDs), one per line, no blanks or regex.
awk 'NF!=1 || $0 !~ /^ocid1\.group\.[a-zA-Z0-9._-]+$/ {exit 1} {print}' "$GROUPS_FILE" > "$TMP/groups"
[[ -s $TMP/groups ]]
# Current names plus v1.6 names, so leftover grants to retired groups are also reported.
printf '%s\n' scca-auditors oci_auditors auditors-readonly auditors-iam-evidence auditors-security-evidence oci-scca-auditors-signin "$DOMAIN" > "$TMP/patterns"
cat "$TMP/groups" >> "$TMP/patterns"
awk -F '\t' -v r="$ROOT" '$1 != r || $2 != "OCI-Auditors-ReadOnly"' "$INV/policies.tsv" > "$TMP/other"
# Exit 1 if findings; 0 if no matches; grep errors fail closed.
if grep -iF -f "$TMP/patterns" "$TMP/other"; then exit 1; else rc=$?; [[ $rc == 1 ]] || exit "$rc"; fi
