# Proposed branch protection for `main` — oci-appdev/scca

Status: **proposal only — not activated.** Applying it needs the repository owner's approval and an organization or repository admin. Prepared 07 Dec 2026.

## Why

Two commits on 07 Dec 2026 (`b12b381`, `7980efe`) went straight to `main` without a pull request, and changed both auditor runbooks. The runbooks and check scripts are ATO evidence for SCCA-IAM-AUD-001/002/003, so every change should have a reviewed, recorded pull request.

## Current state (read 07 Dec 2026)

| Item | Value |
|---|---|
| Visibility | **Public** — see the note at the end |
| Default branch | `main` |
| Repository rulesets | None |
| Classic branch protection | Not readable with the access used; assume none |
| Merge methods allowed | Merge commit, squash, rebase |
| PR authors and mergers (#8–#10) | All `jvnstudio`; commits on `main` are by JVN Studio Network |

## Proposed rules for `main` (repository ruleset)

| Rule | Setting | Purpose |
|---|---|---|
| Require a pull request before merging | On | No direct pushes |
| Required approvals | 1 | Independent review |
| Dismiss stale approvals when new commits are pushed | On | Approval covers the final content |
| Require approval of the most recent reviewable push | On | The last pusher cannot self-approve their own late change |
| Require review from Code Owners | On, with the `CODEOWNERS` below | Reviews by the owners of docs and scripts |
| Require conversation resolution before merging | On | Review comments are closed, not ignored |
| Require status checks to pass | `offline-tests` (proposed workflow below) | 62/62 offline assertions on every PR |
| Block force pushes | On | History cannot be rewritten |
| Restrict deletions | On | `main` cannot be deleted |
| Bypass list | Empty. If the owner insists on an emergency bypass, limit it to one named org admin, "for pull requests only", and record each use in the change ticket | No silent direct pushes |
| Allowed merge methods | Merge commit only | Matches the existing history; keeps PR commits for audit |

### Reviewer prerequisite (blocking)

GitHub does not let a pull request's author approve it. Today every PR is opened by `jvnstudio`, so with "1 required approval" **no PR could be merged** until a second person with write access reviews — for example the ISSO's delegate or another SCCA engineer, with their own GitHub account. Name that reviewer before activating. Do not create a second account for the same person to approve their own work; that defeats the control.

### Proposed `CODEOWNERS`

```
# .github/CODEOWNERS
/docs/                              @oci-appdev/<scca-reviewers-team>
/scripts/auditor-identity-domain/   @oci-appdev/<scca-reviewers-team>
/.github/                           @oci-appdev/<repo-admins-team>
```

### Proposed status check (`.github/workflows/offline-tests.yml`)

```yaml
name: offline-tests
on:
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  offline-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run offline fixture tests (no OCI access)
        working-directory: scripts/auditor-identity-domain
        run: bash test-dry-run.sh
```

The workflow uses no secrets and makes no OCI calls. Add it, and confirm it passes on a PR, before marking it required.

## How the owner would apply it (not run)

In GitHub: **Settings → Rules → Rulesets → New branch ruleset**. Target `main` (Include default branch), enforcement **Active**, then set the rules above. Equivalent API call for an org admin — review before use:

```bash
gh api -X POST repos/oci-appdev/scca/rulesets --input - <<'EOF'
{
  "name": "protect-main",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "bypass_actors": [],
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "pull_request", "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": true,
        "require_last_push_approval": true,
        "required_review_thread_resolution": true,
        "allowed_merge_methods": ["merge"] } },
    { "type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": true,
        "required_status_checks": [ { "context": "offline-tests" } ] } }
  ]
}
EOF
```

Add the `required_status_checks` rule only after the workflow exists and has passed once. Start with enforcement **Evaluate** if the owner wants to see the effect before blocking.

## Verification after activation

1. A direct push to `main` from a non-bypass account is rejected.
2. A PR without an approval, with an unresolved comment, or with a failing `offline-tests` check cannot be merged.
3. A force push and a branch deletion on `main` are rejected.
4. Record the ruleset ID, the date and the approver in the change ticket.

## Note: public repository

The repository is public. It holds no credentials or real identifiers, but the runbooks describe the auditor sign-in design, gates, break-glass approach and rule names for a DoJ environment. Confirm with the ISSO that public visibility is approved; otherwise make the repository private or internal before further work.
