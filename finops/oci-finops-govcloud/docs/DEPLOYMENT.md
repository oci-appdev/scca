# Deployment runbook

Order: **OC2 first, then OC3.** OC3 starts from Gate 0, because nothing proven in OC2 carries over: the OCID,
the namespace, FOCUS availability and Resource Scheduler are all per realm.

**Hold at Gate 2 until the plan and its IAM statements are approved.** Everything before that is read-only.

Use a separate checkout and separate Terraform state for each realm. If you add a remote backend, keep each
realm's state inside that realm.

## Gate 0: offline checks

```
scripts/check.sh
```

Pass: it ends with `all offline checks passed`. The first `terraform init` downloads the OCI provider, so on a
restricted network point Terraform at your provider mirror. Commit the `.terraform.lock.hcl` it creates.

## Gate 1: preflight (read-only)

In Cloud Shell, in the tenancy's home region:

```
python3 scripts/preflight.py --auth cloud_shell
```

| Exit code | Meaning | Do |
|---|---|---|
| 0 | A source works | Use the printed `cost_source` |
| 2 | Only the Usage API works, and why is unresolved | Follow the printed next step, or accept daily detail on purpose |
| 1 | Nothing works, or region and tenancy don't match | Stop and fix |

Record the output with the change ticket.

## Gate 2: plan and approval

```
cd terraform
cp examples/oc2.tfvars.example terraform.tfvars    # oc3.tfvars.example for OC3
terraform init
terraform plan -out=stage1.tfplan
```

Leave `function_image` unset. Reviewers should confirm:

- **Network:** no internet gateway, NAT gateway or public IP. The only route is the service gateway, and the
  only rule is HTTPS out to Oracle Services Network. If you set `subnet_ocid`, Terraform checks that the
  subnet is private, but you must check its routes.
- **IAM in this stage:** one dynamic group and policy for Log Analytics, plus a Vault key policy if
  `kms_key_ocid` is set.
- **IAM in the next stage:** the function's dynamic group and policies, including the cross-tenancy
  `Endorse` for `focus` or `cost_csv`. Review `terraform/iam.tf` now, so nothing in it is a surprise.
- **Authorization boundary:** your ISSO accepts each service used: Functions, Object Storage, Streaming,
  Events, Log Analytics, Management Dashboard, Notifications, Monitoring, Logging, Container Registry and
  Resource Scheduler.

## Gate 3: first apply (after approval)

1. `terraform apply stage1.tfplan`. This creates everything except the function, its policies and its schedule.
2. Build and push the image:
   ```
   docker login ocir.<region>.oci.oraclegovcloud.com
   scripts/build_push.sh <region> <tenancy-namespace> finops/collector 1.0.0
   ```
   `BASE_IMAGE` and `PIP_INDEX_URL` select approved mirrors. Scan the image before going on.
3. Check that all 11 dashboard tiles load. They will be empty.

## Gate 4: second apply and first load

1. Put the printed `function_image` in `terraform.tfvars`. Set `schedule_enabled = false` for now.
2. `terraform plan -out=stage2.tfplan`, have the IAM statements approved, then apply.
3. Wait a few minutes for IAM, then run `scripts/invoke.sh <function_ocid>`.

| Result | Meaning |
|---|---|
| `written` lists files | The source works. For `focus` and `cost_csv` this also proves the OCID and namespace in this realm |
| 404 from the report bucket | OCID, namespace or policy timing. Don't widen the policy. Retry once after 10 minutes, then open an SR |
| `NoSourceData` | Readable, but no reports in the window. Go back to Gate 1 |

## Gate 5: production approval

- One closed month on the dashboard matches Cost Analysis. To load it, raise `lookback_days`, apply, and
  invoke until `remaining` is 0.
- A second invoke writes nothing new, so there is no double counting.
- A test message to the alerts topic reaches the right people.
- `schedule_enabled = true` is applied and the first scheduled run succeeds. If Resource Scheduler isn't
  available, use `scripts/invoke.sh` from cron.

Record the results. For OC2, also update the candidate and `bling` notes in the README. Then start OC3 at Gate 0.

## Rollback

`terraform destroy` won't delete a bucket that still holds objects or old versions, so empty it first.
Records already in Log Analytics stay until you purge them. If you reload the same days later without purging,
they are counted twice.
