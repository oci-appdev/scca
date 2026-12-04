#!/usr/bin/env bash
# SCCA runbook v1.4 Step 4. Read-only OCI calls; evidence stays local.
set -euo pipefail
umask 077
export LC_ALL=C
if [[ $# != 4 || $1 != --live ]]; then
  echo 'Usage: scan-policies.sh --live LABEL EVIDENCE_PARENT INDEPENDENT_COMPARTMENTS.txt' >&2; exit 2
fi
: "${TENANCY_OCID:?Set TENANCY_OCID}"
: "${HOME_REGION:?Set HOME_REGION}"
: "${OCI_CLI_PROFILE:?Set OCI_CLI_PROFILE to approved administrator profile}"
LABEL=$2; PARENT=$3; INDEPENDENT=$4
[[ $LABEL =~ ^[a-zA-Z0-9_-]+$ && -d $PARENT && -f $INDEPENDENT ]]
[[ $TENANCY_OCID =~ ^ocid1\.tenancy\.[a-zA-Z0-9._-]+$ ]]
command -v oci >/dev/null; command -v jq >/dev/null
OUT=$(mktemp -d "$PARENT/iam-inventory-$LABEL.XXXXXX")
trap 'echo "FAILED: incomplete inventory at $OUT" >&2' ERR
# Explicit JSON, profile, home region and pagination; no CLI query/default formatting.
call() { oci "$@" --profile "$OCI_CLI_PROFILE" --region "$HOME_REGION" --output json; }
call iam compartment list --compartment-id "$TENANCY_OCID" \
  --compartment-id-in-subtree true --access-level ANY --lifecycle-state ACTIVE --all > "$OUT/compartments.json"
# An empty tenancy enumeration is not silently accepted: explicit JSON required.
jq -es 'length==1 and (.[0].data | type=="array" and all(.[]; (.id|type=="string" and test("^ocid1\\.compartment\\.[a-zA-Z0-9._-]+$"))))' "$OUT/compartments.json" >/dev/null
{ printf '%s\n' "$TENANCY_OCID"; jq -r '.data[].id' "$OUT/compartments.json"; } | sort -u > "$OUT/expected.txt"
# Independently collected, approved active compartment OCIDs, including root.
awk 'NF!=1 || $0 !~ /^ocid1\.(tenancy|compartment)\.[a-zA-Z0-9._-]+$/ {exit 1} {print}' "$INDEPENDENT" | sort -u > "$OUT/independent.txt"
diff -u "$OUT/independent.txt" "$OUT/expected.txt"
: > "$OUT/scanned.txt"; : > "$OUT/policies.partial.tsv"; : > "$OUT/policy-objects.tsv"; : > "$OUT/empty-stdout.txt"
while IFS= read -r CMP; do
  call iam policy list --compartment-id "$CMP" --all > "$OUT/$CMP.json"
  if [[ ! -s $OUT/$CMP.json ]]; then
    printf '%s\n' "$CMP" >> "$OUT/empty-stdout.txt"
    # Runbook v1.4 hypothesis: successful zero-byte output denotes no policies.
    # Opt in only after confirming this behavior for the installed CLI/realm.
    if [[ ${ALLOW_EMPTY_POLICY_STDOUT:-0} != 1 ]]; then
      echo "Successful but empty stdout for $CMP; verify CLI behavior before opting in" >&2; false
    fi
    printf '{"data":[]}\n' > "$OUT/$CMP.normalized.json"
    SRC="$OUT/$CMP.normalized.json"
  else SRC="$OUT/$CMP.json"; fi
  jq -es 'length==1 and (.[0].data | type=="array" and all(.[]; (.name|type=="string" and length>0 and (test("[\\t\\r\\n]")|not)) and (.statements|type=="array" and all(.[]; type=="string" and length>0))))' "$SRC" >/dev/null
  jq -r --arg c "$CMP" '.data[] | [$c,.name] | @tsv' "$SRC" >> "$OUT/policy-objects.tsv"
  jq -r --arg c "$CMP" '.data[] | .name as $n | .statements[] | [$c,$n,.] | @tsv' "$SRC" >> "$OUT/policies.partial.tsv"
  printf '%s\n' "$CMP" >> "$OUT/scanned.txt"
done < "$OUT/expected.txt"
diff -u "$OUT/expected.txt" "$OUT/scanned.txt"
mv "$OUT/policies.partial.tsv" "$OUT/policies.tsv"
grep -iE 'any-user|any-group|all.domain.users|endorse|admit|define' "$OUT/policies.tsv" > "$OUT/matches.tsv" || test "$?" -eq 1
printf '%s\n' "$TENANCY_OCID" > "$OUT/tenancy.txt"
printf '%s\n' 'Inventory collected and reconciled; manual effective-access review required.' > "$OUT/SCAN_COMPLETE"
printf 'Complete: %s compartments, %s statements -> %s\n' "$(wc -l < "$OUT/scanned.txt")" "$(wc -l < "$OUT/policies.tsv")" "$OUT"
