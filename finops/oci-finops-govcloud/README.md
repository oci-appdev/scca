# OCI FinOps with Log Analytics, for US Government Cloud (OC2) and US Defense Cloud (OC3)

A rebuild of Oracle's commercial-realm walkthrough,
[oci-o11y-solutions / FinOps](https://github.com/oracle-quickstart/oci-o11y-solutions/tree/main/knowledge-content/FinOps/files),
as a Terraform stack.

```
Oracle-managed cost data        your compartment (private subnet, service gateway only)
  FOCUS reports     ─┐
  OCI cost reports  ─┼─> collector function ─> bucket ─> event + stream ─> Log Analytics ─> dashboard
  Usage API         ─┘        ^ daily schedule
```

**Status:** not deployed anywhere. The Python tests pass against in-memory stand-ins. `terraform fmt`,
`validate` and `plan` have not been run. Rollout order is OC2, then OC3, each validated separately: see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Start here: which cost source do you have?

The original depends on FOCUS reports. Oracle's
[Cost Reports page](https://docs.oracle.com/en-us/iaas/Content/Billing/Concepts/costusagereportsoverview.htm)
says those are available in all regions of the *commercial* realms, and does not mention OC2 or OC3.
So the collector accepts three sources and always writes the same 49-column FOCUS layout.

| `cost_source` | Reads | Detail | Cross-tenancy policy |
|---|---|---|---|
| `focus` | `FOCUS Reports/` | Hourly, per resource, tags | Yes |
| `cost_csv` | `reports/cost-csv/`, converted to FOCUS | Hourly, per resource, tags | Yes |
| `usage_api` | Usage API, converted to FOCUS | Daily, per SKU, compartment and region. No resource IDs or tags | No |

`scripts/preflight.py` is read-only and prints the best one your tenancy can use.

### The usage-report tenancy OCID

`focus` and `cost_csv` need the OCID of Oracle's usage-report tenancy in your own realm. Oracle publishes
these in [Commercial Measurement Usage Metrics](https://docs.oracle.com/en-us/iaas/Content/fusion-applications/usage-metrics.htm),
under Government Realm OCIDs (page updated 2026-12-18):

| Realm | Documented candidate |
|---|---|
| OC2 | `ocid1.tenancy.oc2..aaaaaaaa4vlmnfgntxkw6nrozdzlwupdfoat6a26jzdzilo4cpsou6jv6trq` |
| OC3 | `ocid1.tenancy.oc3..aaaaaaaae6uo6t2m4jatxsnrrproaf6y6vrjurxzdyh3yxf3cqdddywjedtq` |

They are **candidates**: that page is about Fusion usage reports, and nothing found so far says they also
serve infrastructure cost reports. In OC1 one tenancy serves both, which makes it likely, not certain.
Terraform has no default for this setting and rejects an OCID from another realm.

A preflight run as an administrator can prove the reports exist, but not that the OCID is right. The OCID is
proven only when a principal that depends on the endorsement reads a report.

### The report namespace

Oracle's examples use `bling`. If yours differs, take it from a report's download link in the Console and set
`--report-namespace` and `report_namespace`.

### If preflight gets a 404

[Oracle's API error reference](https://docs.oracle.com/iaas/Content/API/References/apierrors.htm) says a 404
can mean either "not found" or "not authorized". So preflight checks the realm, home region, namespace,
bucket and existing policies in that order, prints what each one shows, and names a next step. It never
recommends an IAM change. The next step is usually to repeat the check as a tenancy administrator:

- **It works:** the reports exist and the gap is authorization. Take that to IAM review.
- **It still fails:** open an Oracle SR.

## Deploy

Follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). It has an approval gate before anything is created.

## What changed from the original

**For the government realms**

- Realm-aware registry host, endpoints and OCIDs. Regions are limited to the five OC2/OC3 regions.
- Three cost sources instead of FOCUS only.
- The function image is built from Oracle Linux and pushed to your in-realm registry. The original
  points to a third-party prebuilt image on Docker Hub.
- No internet or NAT gateway. The original's cross-tenancy upload through a pre-authenticated URL is
  left out, because it would send cost data over the internet.
- IAM is scoped to one bucket and one function. The function cannot overwrite or delete.
- Optional Vault key for the bucket and stream; bucket and function logs are on.
- Health Checks policy removed (the service isn't offered in OC2/OC3). Alerts use email, not SMS.

**Bugs fixed**

- Four dashboard tiles pointed at saved-search IDs that aren't in the export: Tenant Overage,
  Consumption, Tenant Consumption and Monthly Cost.
- Both "Cost by Compartment" tiles summed `oci_AttributedUsage`, which adds hours to gigabytes. They now
  sum cost.
- The two word clouds counted rows instead of summing cost.
- The "Compartment and Services" tile grouped by resource ID, not compartment.
- Totals were labelled EUR whatever the billing currency. They are now labelled USD.
- The copy function read a single day, so late files were missed. It now looks back over a window.
- Finding no reports counted as success. It now fails and sends an alert.
- Object events are now enabled on the bucket. They are off by default, and the walkthrough doesn't say
  to turn them on.

## Operating it

- **Never load the same cost data twice.** Log Analytics appends and can't update records, so a
  duplicate file doubles the numbers. The collector never replaces a file and refuses a bucket already
  fed by another source.
- **`changed_after_copy`** in a run's result means Oracle changed a file after it was loaded. Purge those
  records in Log Analytics before reloading.
- **`usage_api` takes one snapshot of each day**, three days after it ends. Later adjustments are not
  picked up, so reconcile monthly.
- **Failed runs** go to the `<name_prefix>-alerts` topic. An alarm fires if nothing runs for two days.
- **Overage alert:** in Log Analytics, open the `FO_Total_Overage` search and create a detection rule from
  it, then an alarm on that metric, as in the original. For a simple spend alert, set `monthly_budget_usd`.
- **Tags and resource names** arrive in the cost data. Check that yours carry nothing the log group's
  audience shouldn't see.

## Not verified

| Item | How to settle it |
|---|---|
| Whether your tenancy gets FOCUS or cost-csv files | Preflight |
| Whether the candidate OCIDs serve cost reports | First collector run in each realm, after IAM review |
| Whether `bling` is the namespace in OC2/OC3 | Preflight, or a report's download link in the Console |
| Resource Scheduler in OC2/OC3: the government pages neither list nor exclude it | Preflight. If it fails, set `schedule_enabled = false` and run `scripts/invoke.sh` from cron |
| Terraform | `scripts/check.sh`, then `terraform plan`. So far arguments were only compared with the provider docs |
| Dashboard and parser import | Check that all 11 tiles load after the first apply |
| Usage API accepting all seven default groupings together | Preflight sends the same query. Change `USAGE_GROUP_BY` in the function config if it is rejected |
| `streaming` as the service name in the Vault policy | Only matters with `kms_key_ocid` set |
| Whether each service is inside your authorization boundary | Your ISSO. An endpoint existing is not an authorization |

## Tests

`scripts/check.sh` runs the unit tests, `terraform fmt -check` and `terraform validate`. It never plans or
applies, and needs no OCI credentials. For the unit tests alone:

```
python3 -m unittest discover -s tests
```

## License

The parser package and dashboard are modified from Oracle's repo under the Universal Permissive License
1.0 (`LICENSE.txt`). The function, scripts and Terraform were written new. The third-party function repo
the original links to has no license, so none of its code is used.
