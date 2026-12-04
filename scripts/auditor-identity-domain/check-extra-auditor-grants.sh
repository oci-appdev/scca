#!/usr/bin/env bash
# SCCA v1.4 Step 8a check 2: literal name/OCID detection outside exact root policies.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 ]] || { echo 'Usage: check-extra-auditor-grants.sh INVENTORY_DIR DOMAIN_OCID GROUP_OCIDS.txt' >&2; exit 2; }
INV=$1; DOMAIN=$2; GROUPS_FILE=$3
[[ -f $INV/SCAN_COMPLETE && -f $INV/tenancy.txt && -f $INV/policies.tsv && -s $GROUPS_FILE ]]
[[ $DOMAIN =~ ^ocid1\.domain\.[a-zA-Z0-9._-]+$ ]]
ROOT=$(cat "$INV/tenancy.txt")
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
# Input must contain every auditor group OCID, one per line, no blanks or regex.
awk 'NF!=1 || $0 !~ /^ocid1\.group\.[a-zA-Z0-9._-]+$/ {exit 1} {print}' "$GROUPS_FILE" > "$TMP/groups"
[[ -s $TMP/groups ]]
printf '%s\n' scca-auditors auditors-readonly auditors-iam-evidence auditors-security-evidence "$DOMAIN" > "$TMP/patterns"
cat "$TMP/groups" >> "$TMP/patterns"
awk -F '\t' -v r="$ROOT" '$1 != r || $2 !~ /^(Auditors-A-SCCA-Inventory|Auditors-B-Tenancy-IAM-Audit|Auditors-C-SCCA-Configuration|Auditors-D-Security-Evidence)$/' "$INV/policies.tsv" > "$TMP/other"
# Exit 1 if findings; 0 if no matches; grep errors fail closed.
if grep -iF -f "$TMP/patterns" "$TMP/other"; then exit 1; else rc=$?; [[ $rc == 1 ]] || exit "$rc"; fi
