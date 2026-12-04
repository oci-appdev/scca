# SCCA auditor IAM preflight scripts

Source: [Auditor Identity Domain v1.8](../../docs/OCI_SCCA_Auditor_Identity_Domain.docx) (scripts unchanged since v1.7), Steps 4 and 8a (single group `OCI_Auditors`, single policy `OCI-Auditors-ReadOnly`). These are standalone, read-only implementations with defensive changes, not a new runbook. No IAM changes are made. Use an approved administrator, never an auditor account. Bash, jq, standard Unix tools, OCI CLI for live inventory. Tests replace OCI CLI with a fixture executable; no tenancy access.

## Offline dry run

```bash
bash test-dry-run.sh
```

## Government realm execution (requires change authorization)

Set `TENANCY_OCID`, `HOME_REGION`, `OCI_CLI_PROFILE` to verified approved values. Use an existing protected evidence directory **outside Git** and an independently collected list of active compartment OCIDs including root (one per line). Do not commit exports, identifiers, policy JSON or credentials. Reconcile against the console; Search may lag, omit unauthorized resources or return a limited page. The runbook's secondary diagnostic is:

```bash
oci search resource structured-search --tenant-id "$TENANCY_OCID" \
  --region "$HOME_REGION" --profile "$OCI_CLI_PROFILE" \
  --query-text "query compartment resources where lifecycleState = 'ACTIVE'" \
  --limit 1000 --query 'length(data.items)'
```

This is a returned-page count, not a full tenancy count; investigate mismatches and reconcile all pages/actual OCIDs independently. The script requires independent OCID reconciliation rather than treating this count as proof.

```bash
bash scan-policies.sh --live before "$EVIDENCE_PARENT" "$INDEPENDENT_COMPARTMENTS"
# After policy application and at recertification:
bash scan-policies.sh --live after "$EVIDENCE_PARENT" "$INDEPENDENT_COMPARTMENTS"
# Set INV to completed after-scan directory printed by scanner.
bash check-approved-policies.sh "$INV" "$APPROVED_JSON_DIR"
bash check-extra-auditor-grants.sh "$INV" "$DOMAIN_OCID" "$GROUP_OCIDS_FILE"
```

Approved directory holds `oci-auditors-readonly.json` (nonempty JSON array of the exact approved statements). The group file holds the `OCI_Auditors` group OCID (one per line). Run both checks; both must exit zero, with no output. Nonzero means stop and investigate. Check 1 compares the exact root policy object and its statements; any `OCI-Auditors*` lookalike, a duplicate in another compartment, or a leftover v1.6 `Auditors-A..D` policy fails. Check 2 reports any other policy that mentions the auditor domain, `OCI_Auditors`, a v1.6 group name, the domain OCID or the group OCID. Neither replaces review of broad grants, conditions, aliases, cross-tenancy access, group memberships or effective privileges. Review `matches.tsv`, all policies, and obtain ISSO approval before enabling access.

## Empty compartments

Explicit `{"data":[]}` succeeds. A failed OCI call or invalid JSON always stops. Successful zero-byte policy output is preserved and flagged; default is stop, because actual installed CLI behavior is not yet verified. After confirming the behavior against a known empty compartment and recording the result, the IAM owner may opt in with `ALLOW_EMPTY_POLICY_STDOUT=1` for that run. Normalized empty JSON is stored separately. Empty compartment enumeration is never silently normalized. Partial scans lack `SCAN_COMPLETE`; checks refuse them. Keep evidence protected and run scans during a change freeze or reconcile concurrent changes. Local tests do not validate OC2/OC3, actual CLI output, policy semantics, CP09-01, CM07-PPSM or T01–T35.
