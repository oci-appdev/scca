# SCCA auditor IAM preflight scripts

Sources: [Option A runbook — Auditor Identity Domain v1.8.3](../../docs/OCI_SCCA_Auditor_Identity_Domain.docx), Steps 4 and 8a (dedicated SCCA-Auditors domain), and [Option B runbook — Auditor Access in the Default Domain v1.3 (console-first)](../../docs/OCI_SCCA_Auditor_Identity_Domain_Option_B.docx), Steps 1 and 6b (Default domain; IAM-owner validation). Both options use the single group `OCI_Auditors` and the single policy `OCI-Auditors-ReadOnly` (two baseline statements; optional reads need written ISSO approval). The three check scripts are unchanged since v1.7; `test-dry-run.sh` gained Default-domain fixtures in Option B v1.2. These are standalone, read-only implementations with defensive changes, not a new runbook. No IAM changes are made. Use an approved administrator, never an auditor account. Bash, jq, standard Unix tools, OCI CLI for live inventory. Tests replace OCI CLI with a fixture executable; no tenancy access.

## Offline dry run

```bash
bash test-dry-run.sh
```

Expected last line: `PASS: 62 offline assertions (plus shell syntax and completion-marker checks); zero real OCI calls`. Fixtures cover both options: Option A cases (failed, blank, malformed and empty CLI output; extra, lookalike and legacy grants; approved-file order, missing, changed and deleted) and Option B cases (exact `'Default'/'OCI_Auditors'` policy; Default-qualified, bare-group, group-OCID and domain-OCID grants that check 2 must flag; a broad `any-user` grant that check 2 does not flag but `matches.tsv` lists for manual review). Rerun from the reviewed commit before any pilot and keep the output with the ticket.

## Government realm execution (requires change authorization)

After the offline tests pass, follow the complete ordered preflight in Option A Step 4 or Option B v1.3 Step 1 (full command procedure in [archived v1.2.3 Step 1g](https://github.com/oci-appdev/scca/blob/b12b3814e61f0da6839d3df3a72a3fbc1dd4f739/docs/OCI_SCCA_Auditor_Identity_Domain_Option_B.docx)): configure the approved CLI profile and environment variables, verify tenancy and home region, test a known empty compartment, obtain the independent compartment inventory, run the initial read-only scan, and review findings before policy creation. Do not run the two post-policy checks as an acceptance gate against the initial before-scan.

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

Approved directory holds `oci-auditors-readonly.json` (nonempty JSON array of the exact approved statements). The group file holds the `OCI_Auditors` group OCID (one per line). Run both checks and record each exit code, stdout and stderr. Option A has two outcomes: PASS (both exit zero with no output) or FAIL (anything else: stop and investigate). Check 2 exits 1 both for findings (lines printed) and for invalid input (nothing printed); treat exit 1 with no output as an input error. Check 1 compares the exact root policy object and its statements; any `OCI-Auditors*` lookalike, a duplicate in another compartment, or a leftover v1.6 `Auditors-A..D` policy fails. Check 2 reports any other policy that mentions the auditor domain, `OCI_Auditors`, a v1.6 group name, the domain OCID or the group OCID. Neither replaces review of broad grants, conditions, aliases, cross-tenancy access, group memberships or effective privileges. Review `matches.tsv`, all policies, and obtain ISSO approval before enabling access.

**Option B (Default domain).** Pass the Default domain OCID as `DOMAIN_OCID` and use the `'Default'/'OCI_Auditors'` statements in the approved file. Option B has three outcomes, with the commands in archived Option B v1.2.3 Step 7 (v1.3 Step 6b describes acceptance outcomes): **PASS** — both exit zero, all output and error files empty. **ISSO DISPOSITION** — check 1 passes; check 2 exits 1 with no stderr, and every printed line matches only the Default domain OCID (none contains the `OCI_Auditors` name, a group OCID or a retired group name). After an effective-access review the ISSO may sign a disposition naming those exact lines and the sha256 of the output; a new or changed line on a later run is FAIL. **FAIL** — everything else, including exit 2 or other codes, exit 1 with no output, any stderr, and any line naming auditors. Execution errors and auditor grants are never dispositioned. Do not edit the patterns to make a check pass.

## Empty compartments

Explicit `{"data":[]}` succeeds. A failed OCI call or invalid JSON always stops. Successful zero-byte policy output is preserved and flagged; default is stop, because actual installed CLI behavior is not yet verified. After confirming the behavior against a known empty compartment and recording the result, the IAM owner may opt in with `ALLOW_EMPTY_POLICY_STDOUT=1` for that run. Normalized empty JSON is stored separately. Empty compartment enumeration is never silently normalized. Partial scans lack `SCAN_COMPLETE`; checks refuse them. Keep evidence protected and run scans during a change freeze or reconcile concurrent changes. Local tests do not validate OC2/OC3, actual CLI output, policy semantics, CP09-01, CM07-PPSM or T01–T35.
