#!/usr/bin/env bash
# Offline fixture tests. Never invoke the real OCI CLI.
set -euo pipefail
HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/evidence" "$T/approved"
export TENANCY_OCID=ocid1.tenancy.oc2..fixture HOME_REGION=fixture-region OCI_CLI_PROFILE=fixture
C1=ocid1.compartment.oc2..one; C2=ocid1.compartment.oc2..empty
DOMAIN=ocid1.domain.oc2..fixture; GROUP=ocid1.group.oc2..fixture
printf '%s\n' "$TENANCY_OCID" "$C1" "$C2" > "$T/independent"
printf '%s\n' "$GROUP" > "$T/groups"
APPROVED="$T/approved/oci-auditors-readonly.json"
printf '["Allow group auditor to inspect instances in compartment SCCA","Allow group auditor to read volumes in compartment SCCA"]\n' > "$APPROVED"
cat > "$T/bin/oci" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == iam && $3 == list ]] || exit 99
case $2 in
compartment)
  [[ ${CASE:-ok} != missing ]] || { printf '{"data":[]}'; exit 0; }
  printf '{"data":[{"id":"ocid1.compartment.oc2..one"},{"id":"ocid1.compartment.oc2..empty"}]}' ;;
policy)
  case $5 in
  *..fixture)
    if [[ ${CASE:-ok} == default_* ]]; then
      jq -n --arg a "Allow group 'Default'/'OCI_Auditors' to inspect all-resources in compartment SCCA" \
            --arg b "Allow group 'Default'/'OCI_Auditors' to read instances in compartment SCCA" \
            '{data:[{name:"OCI-Auditors-ReadOnly",statements:[$a,$b]}]}'
    else
      printf '{"data":[{"name":"OCI-Auditors-ReadOnly","statements":["Allow group auditor to inspect instances in compartment SCCA","Allow group auditor to read volumes in compartment SCCA"]}]}'
    fi ;;
  *..empty)
    case ${CASE:-ok} in
    blank) exit 0;; failed) exit 7;; malformed) printf 'not json';; whitespace) printf '   ';; multi) printf '{"data":[]}{"data":[]}';; null) printf '{"data":null}';; *) printf '{"data":[]}';; esac ;;
  *..one)
    case ${CASE:-ok} in
    extra) printf '{"data":[{"name":"Other","statements":["Allow group id ocid1.group.oc2..fixture to inspect instances in compartment SCCA"]}]}' ;;
    lookalike) printf '{"data":[{"name":"OCI-Auditors-ReadOnly","statements":["Allow group SCCA-Auditors/OCI_Auditors to inspect instances in compartment SCCA"]}]}' ;;
    legacy) printf '{"data":[{"name":"Auditors-A-SCCA-Inventory","statements":["Allow group SCCA-Auditors/Auditors-ReadOnly to inspect instances in compartment SCCA"]}]}' ;;
    legacygroup) printf '{"data":[{"name":"Other","statements":["Allow group Auditors-IAM-Evidence to read audit-events in tenancy"]}]}' ;;
    baregroup) printf '{"data":[{"name":"Other","statements":["Allow group OCI_Auditors to read buckets in compartment SCCA"]}]}' ;;
    default_qualified) jq -n --arg x "Allow group 'Default'/'OCI_Auditors' to read buckets in compartment SCCA" '{data:[{name:"Other",statements:[$x]}]}' ;;
    default_bare) printf '{"data":[{"name":"Other","statements":["Allow group OCI_Auditors to manage all-resources in tenancy"]}]}' ;;
    default_group_ocid) printf '{"data":[{"name":"Other","statements":["Allow group id ocid1.group.oc2..fixture to read buckets in compartment SCCA"]}]}' ;;
    default_domain_ocid) printf '{"data":[{"name":"Other","statements":["Allow any-user to inspect compartments in tenancy where request.principal.id = '\''ocid1.domain.oc2..fixture'\''"]}]}' ;;
    default_broad) printf '{"data":[{"name":"Other","statements":["Allow any-user to inspect compartments in tenancy"]}]}' ;;
    *) printf '{"data":[]}' ;; esac ;;
  *) exit 99;; esac ;;
*) exit 99;; esac
MOCK
chmod +x "$T/bin/oci"
export PATH="$T/bin:$PATH"
for f in "$HERE"/*.sh; do bash -n "$f"; done
pass=0
ok() { "$@" > "$T/stdout" 2> "$T/stderr" || { cat "$T/stdout" "$T/stderr"; echo "FAIL expected success: $*"; exit 1; }; pass=$((pass+1)); }
fail() { if "$@" > "$T/stdout" 2> "$T/stderr"; then echo "FAIL expected nonzero: $*"; exit 1; fi; pass=$((pass+1)); }
scan() { bash "$HERE/scan-policies.sh" --live "$1" "$T/evidence" "$T/independent"; }
inv() { local files=("$T/evidence/iam-inventory-$1."*); [[ ${#files[@]} == 1 && -d ${files[0]} ]]; printf '%s\n' "${files[0]}"; }
check1() { bash "$HERE/check-approved-policies.sh" "$1" "$T/approved"; }
check2() { bash "$HERE/check-extra-auditor-grants.sh" "$1" "$DOMAIN" "$T/groups"; }
ok scan ok; I=$(inv ok); ok check1 "$I"; ok check2 "$I"
export CASE=blank; fail scan blank_default; [[ ! -e $(inv blank_default)/SCAN_COMPLETE ]]
export ALLOW_EMPTY_POLICY_STDOUT=1; ok scan blank_optin; I=$(inv blank_optin); [[ -s $I/empty-stdout.txt && -f $I/SCAN_COMPLETE ]]; unset ALLOW_EMPTY_POLICY_STDOUT
for mode in failed malformed whitespace multi null missing; do export CASE=$mode; fail scan "$mode"; I=$(inv "$mode"); [[ ! -e $I/SCAN_COMPLETE ]]; fail check1 "$I"; fail check2 "$I"; done
export CASE=extra; ok scan extra; I=$(inv extra); ok check1 "$I"; fail check2 "$I"
export CASE=lookalike; ok scan lookalike; I=$(inv lookalike); fail check1 "$I"; fail check2 "$I"
export CASE=legacy; ok scan legacy; I=$(inv legacy); fail check1 "$I"; fail check2 "$I"
# Grants that name a retired v1.6 group, or OCI_Auditors without the domain prefix, are reported.
for mode in legacygroup baregroup; do export CASE=$mode; ok scan "$mode"; I=$(inv "$mode"); ok check1 "$I"; fail check2 "$I"; done
export CASE=ok; I=$(inv ok)
# Statement order in the approved file does not matter.
printf '["Allow group auditor to read volumes in compartment SCCA","Allow group auditor to inspect instances in compartment SCCA"]\n' > "$APPROVED"; ok check1 "$I"
# A missing, extra or changed approved statement fails.
printf '["Allow group auditor to inspect instances in compartment SCCA"]\n' > "$APPROVED"; fail check1 "$I"
printf '["different approved statement"]\n' > "$APPROVED"; fail check1 "$I"
rm "$APPROVED"; fail check1 "$I"
printf '\n' > "$T/groups"; fail check2 "$I"
# Option B: exact Default policy, unauthorized additional grants, broad-grant diagnostic.
printf '%s\n' "$GROUP" > "$T/groups"
jq -n --arg a "Allow group 'Default'/'OCI_Auditors' to inspect all-resources in compartment SCCA" \
      --arg b "Allow group 'Default'/'OCI_Auditors' to read instances in compartment SCCA" '[$a,$b]' > "$APPROVED"
export CASE=default_ok; ok scan default_ok; I=$(inv default_ok); ok check1 "$I"; ok check2 "$I"
for mode in default_qualified default_bare default_group_ocid default_domain_ocid; do
  export CASE=$mode; ok scan "$mode"; I=$(inv "$mode"); ok check1 "$I"; fail check2 "$I"
done
export CASE=default_broad; ok scan default_broad; I=$(inv default_broad); ok check1 "$I"; ok check2 "$I"
# Broad grants remain a mandatory manual review; literal check2 cannot prove effective access.
ok grep -F 'Allow any-user to inspect compartments in tenancy' "$I/matches.tsv"
echo "PASS: $pass offline assertions (plus shell syntax and completion-marker checks); zero real OCI calls"
