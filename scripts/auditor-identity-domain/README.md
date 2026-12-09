# SCCA auditor IAM preflight scripts

Sources: [Option A runbook — Auditor Identity Domain v1.8.3](../../docs/OCI_SCCA_Auditor_Identity_Domain.docx), Steps 4 and 8a (dedicated SCCA-Auditors domain), and [Option B runbook — Auditor Access in the Default Domain v1.3.2 (console-first)](../../docs/OCI_SCCA_Auditor_Identity_Domain_Option_B.docx), Steps 1 and 6b (Default domain). The Option B runbook has no terminal commands: **this README is the authoritative command procedure for the IAM owner** for both options. Both options use the single group `OCI_Auditors` and the single policy `OCI-Auditors-ReadOnly` (two baseline statements; optional reads need written ISSO approval).

The three check scripts are unchanged since v1.7; `test-dry-run.sh` gained Default-domain fixtures in Option B v1.2. These are standalone, read-only implementations, not a new runbook. No IAM changes are made by the scripts. Use an approved administrator, never an auditor account. Requires Bash, jq, standard Unix tools and the OCI CLI for live inventory. Tests replace the OCI CLI with a fixture executable; no tenancy access.

Do not commit exports, identifiers, policy JSON, evidence or credentials to Git.

## Order of work

| # | Section | When | Gate |
|---|---|---|---|
| 1 | Offline dry run | Before any live access | 62/62 PASS |
| 2 | Live environment setup | Authorized read-only window | Tenancy and region verified |
| 3 | Known-empty compartment test | Before the first scan | Empty-output behavior recorded |
| 4 | Independent compartment inventory | Before the first scan | Owner-supplied, outside Git |
| 5 | Before-scan and review | Before any auditor policy (G9) | `SCAN_COMPLETE`; ISSO sign-off on findings |
| 6 | Approved policy file | Before policy creation | Matches the approved baseline |
| 7 | After-scan and acceptance checks | After policy creation and at recertification | PASS, or (Option B only) ISSO DISPOSITION |

Do not run the two post-policy checks (section 7) as an acceptance gate against the before-scan.

## 1. Offline dry run

From the reviewed repository checkout:

```bash
cd scripts/auditor-identity-domain
bash test-dry-run.sh
```

Expected last line: `PASS: 62 offline assertions (plus shell syntax and completion-marker checks); zero real OCI calls`. Stop if the exit status is nonzero or any assertion fails. Keep the output and the reviewed Git commit in the change ticket, and rerun from the reviewed commit before any pilot or activation.

Fixtures cover both options: Option A cases (failed, blank, malformed and empty CLI output; extra, lookalike and legacy grants; approved-file order, missing, changed and deleted) and Option B cases (exact `'Default'/'OCI_Auditors'` policy; Default-qualified, bare-group, group-OCID and domain-OCID grants that check 2 must flag; a broad `any-user` grant that check 2 does not flag but `matches.tsv` lists for manual review).

## 2. Live environment setup (requires change authorization)

Continue only under authorized read-only access, with the approved administrator CLI profile. Replace every placeholder with verified values. Use a dedicated, approved evidence directory outside Git.

```bash
umask 077
export TENANCY_OCID="<verified-tenancy-root-OCID>"
export HOME_REGION="<verified-home-region>"
export OCI_CLI_PROFILE="<approved-admin-profile>"
export EVIDENCE_PARENT="$HOME/scca-audit-evidence"          # or the approved location
export INDEPENDENT_COMPARTMENTS="$EVIDENCE_PARENT/independent-compartments.txt"
mkdir -p "$EVIDENCE_PARENT"
chmod 700 "$EVIDENCE_PARENT"
```

Verify connectivity and identity (read-only):

```bash
oci iam tenancy get --tenancy-id "$TENANCY_OCID" \
  --profile "$OCI_CLI_PROFILE" --region "$HOME_REGION" --output json
oci iam region-subscription list --tenancy-id "$TENANCY_OCID" \
  --profile "$OCI_CLI_PROFILE" --region "$HOME_REGION" --output json
```

The tenancy and home region returned must match the approved government tenancy and `HOME_REGION`. Stop on any error, mismatch, unexpected realm or insufficient permission. Record the verified identifiers and the CLI version in the protected ticket.

## 3. Known-empty compartment test

Pick an independently verified compartment that holds no IAM policies.

```bash
rc=0
oci iam policy list --compartment-id "<known-empty-compartment-OCID>" \
  --all --profile "$OCI_CLI_PROFILE" --region "$HOME_REGION" \
  --output json > "$EVIDENCE_PARENT/empty-check.json" || rc=$?
printf "exit=%s bytes=%s\n" "$rc" "$(wc -c < "$EVIDENCE_PARENT/empty-check.json")"
cat "$EVIDENCE_PARENT/empty-check.json"
```

| Result | Action |
|---|---|
| exit 0 and `{"data":[]}` | Continue normally |
| exit 0 and zero bytes | Stop and investigate. Only after confirming this CLI behavior and recording IAM-owner approval may `ALLOW_EMPTY_POLICY_STDOUT=1` be set, for one scan run (section 5) |
| Nonzero, malformed JSON, whitespace only, or an unexpected policy | Stop and resolve; do not opt in |

## 4. Independent compartment inventory

The SCCA platform owner supplies every ACTIVE compartment OCID plus the tenancy root, from an approved independent inventory or console review — never from the scanner's own enumeration. One OCID per line; no headers, comments or blank lines.

```bash
vi "$INDEPENDENT_COMPARTMENTS"
chmod 600 "$INDEPENDENT_COMPARTMENTS"
wc -l "$INDEPENDENT_COMPARTMENTS"            # diagnostic only
```

Optional secondary diagnostic (a returned-page count, not proof of completeness; Search can lag or omit unauthorized resources):

```bash
oci search resource structured-search --tenant-id "$TENANCY_OCID" \
  --region "$HOME_REGION" --profile "$OCI_CLI_PROFILE" \
  --query-text "query compartment resources where lifecycleState = 'ACTIVE'" \
  --limit 1000 --query 'length(data.items)'
```

The scanner compares the actual OCID sets. A mismatch is a failed gate, not a reason to replace the independent file with scanner output.

## 5. Before-scan and review (G9)

Run from `scripts/auditor-identity-domain` after sections 1–4 pass. `--live` runs read-only OCI CLI list operations only. Use a new label for each rerun.

```bash
bash scan-policies.sh --live before "$EVIDENCE_PARENT" "$INDEPENDENT_COMPARTMENTS"
# only if the section 3 zero-byte exception was approved, for this run alone:
# ALLOW_EMPTY_POLICY_STDOUT=1 bash scan-policies.sh --live before "$EVIDENCE_PARENT" "$INDEPENDENT_COMPARTMENTS"

export INV="<exact-completed-inventory-directory printed by the scanner>"
test -f "$INV/SCAN_COMPLETE" && cat "$INV/SCAN_COMPLETE"
ls -l "$INV"
```

Require exit 0 and `SCAN_COMPLETE`. Then review:

```bash
less "$INV/matches.tsv"
less "$INV/policies.tsv"
diff -u "$INV/independent.txt" "$INV/scanned.txt"
```

Review every statement in `policies.tsv` and `policy-objects.tsv`, `empty-stdout.txt` and raw JSON. A zero-match result is not proof of least privilege. Record compartment, policy, statement, effective access, owner, remediation and disposition. Review group membership, All Domain Users, `any-user` / `any-group`, direct roles, cross-tenancy and conditional grants. Obtain ISSO sign-off on the findings and resolve unauthorized access and incomplete scans before going further.

**Option B — existing accounts.** For each planned auditor, check whether the person already has a Default account (the console search in runbook Step 1 is equivalent):

```bash
oci identity-domains users list --endpoint "$DOMAIN_URL" \
  --filter 'emails.value eq "<person-work-email>"' --attributes userName,groups
```

Auditors use auditor-only AD accounts. If the person already has a Default account, the auditor account needs a different, approved mail value, because username and email must be unique in Default and equal the SAML NameID.

## 6. Approved policy file

Create the approved file before the policy is created in the console. `APPROVED_JSON_DIR` and `GROUP_OCIDS_FILE` are protected paths outside Git.

```bash
export APPROVED_JSON_DIR="$EVIDENCE_PARENT/approved"
mkdir -p "$APPROVED_JSON_DIR"
```

Option A (`'SCCA-Auditors'/'OCI_Auditors'`) or Option B (`'Default'/'OCI_Auditors'`) — use exactly the approved statements, for example Option B:

```bash
cat > "$APPROVED_JSON_DIR/oci-auditors-readonly.json" <<'EOF'
[
  "Allow group 'Default'/'OCI_Auditors' to inspect all-resources in compartment SCCA",
  "Allow group 'Default'/'OCI_Auditors' to read instances in compartment SCCA"
]
EOF
```

Add only ISSO-approved optional reads, in the same order as the created policy. Write the `OCI_Auditors` group OCID recorded when the bridge first synced the group (runbook Step 3; the OCID, not the SCIM ID) to `GROUP_OCIDS_FILE`, one per line, and set `DOMAIN_OCID` to the auditor domain OCID (Option A) or the Default domain OCID (Option B):

```bash
export GROUP_OCIDS_FILE="$EVIDENCE_PARENT/group-ocids.txt"
printf '%s\n' "<OCI_Auditors-group-OCID>" > "$GROUP_OCIDS_FILE"; chmod 600 "$GROUP_OCIDS_FILE"
export DOMAIN_OCID="<auditor-or-Default-domain-OCID>"
```

## 7. After-scan and acceptance checks

After approved policy creation, and at every recertification, collect a fresh after-scan and run both checks, recording exit code, stdout and stderr:

```bash
bash scan-policies.sh --live after "$EVIDENCE_PARENT" "$INDEPENDENT_COMPARTMENTS"
export INV="<exact-completed after-scan directory>"
test -f "$INV/SCAN_COMPLETE"
cd "$EVIDENCE_PARENT"
rc1=0; bash <repo>/scripts/auditor-identity-domain/check-approved-policies.sh "$INV" "$APPROVED_JSON_DIR" \
  > approved.out 2> approved.err || rc1=$?
rc2=0; bash <repo>/scripts/auditor-identity-domain/check-extra-auditor-grants.sh "$INV" "$DOMAIN_OCID" "$GROUP_OCIDS_FILE" \
  > extra.out 2> extra.err || rc2=$?
# Option B: lines whose only match is the Default domain OCID (no auditor name, group OCID or retired name)
grep -viF -e scca-auditors -e oci_auditors -e auditors-readonly -e auditors-iam-evidence \
  -e auditors-security-evidence -e oci-scca-auditors-signin -f "$GROUP_OCIDS_FILE" extra.out > domain-only.out || true
echo "rc1=$rc1 rc2=$rc2"; wc -l < extra.out
cmp -s extra.out domain-only.out && echo domain-only
sha256sum extra.out
```

Check 1 compares the exact root policy object and its statements; any `OCI-Auditors*` lookalike, a duplicate in another compartment, or a leftover v1.6 `Auditors-A..D` policy fails. Check 2 reports any other policy that mentions the auditor domain, `OCI_Auditors`, a v1.6 group name, the domain OCID or the group OCID. Check 2 exits 1 both for findings (lines printed) and for invalid input (nothing printed).

**Option A outcomes**

| Outcome | Condition |
|---|---|
| PASS | `rc1=0`, `rc2=0`, and all four `.out` / `.err` files empty |
| FAIL | Anything else. Stop and investigate |

**Option B outcomes**

| Outcome | Condition | Action |
|---|---|---|
| PASS | `rc1=0`, `rc2=0`, all four files empty | Continue |
| ISSO DISPOSITION | `rc1=0` with empty output; `rc2=1`; `extra.err` empty; `extra.out` not empty and identical to `domain-only.out` (every line matches only the Default domain OCID) | Effective-access review of each line; the ISSO may sign the disposition below. Continue only after signature |
| FAIL | Anything else: `rc1` not 0; `rc2=2` or any code other than 0/1; `rc2=1` with empty `extra.out` (input error); any stderr; any line naming `OCI_Auditors`, a group OCID or a retired group name; an undispositioned line | Stop. Never dispositioned |

**ISSO disposition record (Option B).** Keep together in the evidence package: `extra.out`, `domain-only.out`, the `sha256sum` of `extra.out`, the scan directory name, the reviewed Git commit, and the signed disposition. The disposition names each exact line and states that, after effective-access review, it grants `OCI_Auditors` members and auditor-only accounts nothing beyond `OCI-Auditors-ReadOnly`. On every later run, a new or changed line is FAIL until reviewed again. Execution errors and grants that name auditors are never dispositioned. Do not edit the scripts or patterns to make a check pass.

Neither check replaces review of broad grants, conditions, aliases, cross-tenancy access, group memberships or effective privileges. A broad grant such as `any-user` passes check 2 but appears in `matches.tsv`; review it manually.

## Empty compartments

Explicit `{"data":[]}` succeeds. A failed OCI call or invalid JSON always stops. Successful zero-byte policy output is preserved and flagged; default is stop, because actual installed CLI behavior is not yet verified. After confirming the behavior against a known empty compartment (section 3) and recording the result, the IAM owner may opt in with `ALLOW_EMPTY_POLICY_STDOUT=1` for that run. Normalized empty JSON is stored separately. Empty compartment enumeration is never silently normalized. Partial scans lack `SCAN_COMPLETE`; checks refuse them. Keep evidence protected and run scans during a change freeze or reconcile concurrent changes. Local tests do not validate OC2/OC3, actual CLI output, policy semantics, CP09-01, CM07-PPSM or T01–T35.
