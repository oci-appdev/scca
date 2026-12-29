# Mastering Cloud Cost Control with OCI Log Analytics in OC2 and OC3

Follow the nine steps in [Oracle’s FinOps walkthrough](https://github.com/oracle-quickstart/oci-o11y-solutions/tree/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files) for **one tenancy in its home region**. Use the Console to manage resources and an authorized CLI session to prepare the imports and create the object collection rule. A daily function writes cost data in the FOCUS parser layout to a private bucket. Object events reach Log Analytics through a dedicated stream, then feed the dashboard and alert.

[Architecture][fig3] · [Dashboard][fig1] · [Overage alert][fig2]

## Before you begin

- Choose the home region in both the Console and CLI. Repeat the entire walkthrough independently in each realm. Keep the function, bucket, stream, Log Analytics group and dashboard together in one dedicated compartment.
- Confirm Log Analytics is onboarded and the services are authorized for this workload. **Live object collection requires a stream with a public endpoint.** A private stream endpoint is unsupported. If your boundary forbids that endpoint, stop before provisioning. Keep the bucket private and use a private function subnet with a service gateway to regional Oracle services.
- Use an approved workstation or Cloud Shell with OCI CLI, the OCI Python SDK and Python 3.9+. Run commands from `finops/oci-finops-govcloud` in a local checkout. Use an approved Linux AMD64 container builder for the function.
- Check **Billing & Cost Management → Cost and Usage Reports** for native FOCUS or proprietary CSV files. Step 3 identifies the available source for this tenancy. Only the function writes report objects. This guide does not transfer data between customer tenancies or realms.

| Realm | Supported region identifiers |
|---|---|
| [OC2](https://docs.oracle.com/en-us/iaas/Content/gov-cloud/govfedramp.htm) | `us-langley-1`, `us-luke-1` |
| [OC3](https://docs.oracle.com/en-us/iaas/Content/gov-cloud/govfeddod.htm) | `us-gov-ashburn-1`, `us-gov-chicago-1`, `us-gov-phoenix-1` |

Use the same tenancy and identity for the CLI and preflight. On a Compute VM authorized for instance principals, run `export OCI_CLI_AUTH=instance_principal` first. For a named local profile, set `export OCI_CLI_PROFILE=YOUR_PROFILE`. Replace the placeholders and confirm the namespace lookup succeeds.

```bash
export REGION='<home region identifier>'
export TENANCY='<your tenancy OCID>'
export COMPARTMENT='<FinOps compartment OCID>'
export NS="$(oci os ns get --region "$REGION" --query data --raw-output)"
```

## 1. Create Object Storage in your tenancy

Open **Storage → Object Storage → Buckets → Create bucket**. Select the FinOps compartment. Name the Standard bucket `Cost_Usage_Reports`, keep visibility private and enable **Emit object events**. Reserve the empty bucket for this feed. Record its namespace, name and URL. Check the namespace against `$NS`. [Bucket example][fig4]

**Encryption and access evidence.** Check the authorization to operate (ATO) requirements before the first write. If customer-managed encryption is required, [assign the approved regional Vault key to the bucket](https://docs.oracle.com/en-us/iaas/Content/Object/Tasks/managingbuckets_topic-To_assign_a_Vault_master_encryption_key_to_a_bucket.htm) and verify the service has permission to use it. Record the key OCID and encryption settings. Never export key material.

In the [bucket’s Logs panel](https://docs.oracle.com/en-us/iaas/Content/Object/Tasks/create-log.htm), enable **Read Access Events** and **Write Access Events** separately. Select an approved OCI Logging log group, limit access and set retention per your audit requirements. In step 7, verify both a collector write and a Log Analytics read. Keep the log identifiers and timestamps with the deployment evidence.

## 2. Set up IAM policies

In **Identity & Security → Domains → your domain → Dynamic groups**, add the two groups below. Use a dedicated compartment, since the first rule matches every function in it. For shared compartments, restrict membership to the specific function OCID after creation. Use your domain-qualified names where required.

**dg-fn-copy-CUR-reports**

```text
ALL {resource.type='fnfunc', resource.compartment.id='<FinOps compartment OCID>'}
```

**LogAnalyticsObjectCollectionRule**

```text
ALL {resource.type='loganalyticsobjectcollectionrule', resource.compartment.id='<FinOps compartment OCID>'}
```

In **Identity & Security → Policies**, have your IAM administrator review these statements. Replace `<FinOps>` with the compartment name or path. Put tenancy-wide statements at the root. Use an operator already authorized for Functions, the subnet, registry, Log Analytics, Streaming, dashboards, scheduling, Monitoring and Notifications. For the operator creating the collection rule, follow [Oracle’s operator permissions and resource principal policy](https://docs.oracle.com/en-us/iaas/log-analytics/doc/collect-logs-from-your-oci-object-storage-bucket.html).

```text
Allow dynamic-group dg-fn-copy-CUR-reports to {OBJECT_INSPECT, OBJECT_READ, OBJECT_CREATE} in compartment <FinOps> where target.bucket.name = 'Cost_Usage_Reports'
Allow dynamic-group LogAnalyticsObjectCollectionRule to read buckets in compartment <FinOps>
Allow dynamic-group LogAnalyticsObjectCollectionRule to read objects in compartment <FinOps> where target.bucket.name = 'Cost_Usage_Reports'
Allow dynamic-group LogAnalyticsObjectCollectionRule to manage cloudevents-rules in compartment <FinOps>
Allow dynamic-group LogAnalyticsObjectCollectionRule to inspect compartments in tenancy
Allow dynamic-group LogAnalyticsObjectCollectionRule to use tag-namespaces in tenancy where all {target.tag-namespace.name = /oracle-tags/}
Allow dynamic-group LogAnalyticsObjectCollectionRule to {STREAM_CONSUME} in compartment <FinOps>
```

The operator group also needs permissions to create the rule. Where equivalent access is absent, review this example for the dedicated compartment. Replace `finOps` with the operator group.

```text
Allow group finOps to use loganalytics-object-collection-rule in compartment <FinOps>
Allow group finOps to {LOG_ANALYTICS_LOG_GROUP_UPLOAD_LOGS} in compartment <FinOps>
Allow group finOps to {LOG_ANALYTICS_SOURCE_READ} in tenancy
Allow group finOps to {BUCKET_UPDATE, BUCKET_READ, BUCKET_INSPECT} in compartment <FinOps>
Allow group finOps to {OBJECT_INSPECT, OBJECT_READ} in compartment <FinOps>
Allow group finOps to {STREAM_READ, STREAM_CONSUME} in compartment <FinOps>
```

For report files, confirm the Oracle-owned **infrastructure cost report** tenancy OCID for your realm with Oracle or your tenancy administrator. Use these two statements together in one root policy. Grant the operator group read access only if it also needs to list the reports. Never substitute your own tenancy OCID for the reporting tenancy.

```text
Define tenancy usage-report as <confirmed Oracle reporting tenancy OCID in this realm>
Endorse dynamic-group dg-fn-copy-CUR-reports to read objects in tenancy usage-report
```

[Oracle’s Fusion usage table](https://docs.oracle.com/en-us/iaas/Content/fusion-applications/usage-metrics.htm) lists the following **candidates**. They are diagnostic references only. Confirm applicability to infrastructure reports before using either in a policy.

| Realm | Fusion reporting tenancy |
|---|---|
| OC2 | `ocid1.tenancy.oc2..aaaaaaaa4vlmnfgntxkw6nrozdzlwupdfoat6a26jzdzilo4cpsou6jv6trq` |
| OC3 | `ocid1.tenancy.oc3..aaaaaaaae6uo6t2m4jatxsnrrproaf6y6vrjurxzdyh3yxf3cqdddywjedtq` |

## 3. Create the function and schedule

### 3A. Read the preflight result

**Already have `COST_SOURCE=cost_csv`?** If the home region is correct and Log Analytics shows `True`, continue to **3B in the OCI Console**. Keep `cost_csv` for 3D. Leave [prepare.py](scripts/prepare.py) and [invoke.sh](scripts/invoke.sh) for step 7.

Run commands from `finops/oci-finops-govcloud` in the SCCA checkout. [Preflight](scripts/preflight.py) checks the selected identity. It creates no resources, writes no configuration and does not export shell variables. Run **one** command for your environment if you still need the check.

| Environment | Command |
|---|---|
| OCI Cloud Shell | `python3 scripts/preflight.py --auth cloud_shell` |
| Compute VM with an authorized instance principal | `python3 scripts/preflight.py --auth instance_principal` |
| Workstation with an OCI profile | `python3 scripts/preflight.py --auth config --profile YOUR_PROFILE` |

Read the last line. To check the exit code, run `echo $?` immediately after preflight. Check the home region and Log Analytics onboarding separately, even on exit 0. If the home region differs, select it in the Console and CLI, update `REGION` and repeat the check there.

| Result | Next action |
|---|---|
| Exit 0, `COST_SOURCE=cost_csv` | Use `cost_csv`. The function converts Oracle CSV reports to the `FOCUS_OCI` parser layout. Keep the report access policy from step 2. |
| Exit 0, `COST_SOURCE=focus` | Use `focus` for native FOCUS files. Keep the report access policy from step 2. |
| Exit 0, `COST_SOURCE=usage_api` | Review the [summary limitations and IAM requirements](#if-oracle-does-not-publish-focus-files-in-your-tenancy) before choosing this source. |
| Exit 2, `provisional` | Pause and follow the printed finding. Verify report access before choosing a fallback. |
| Exit 1, no source, or a traceback | Stop. Check authentication, region and tenancy, resolve the reported error and repeat preflight. |

**Example.** If FOCUS is readable but empty, CSV reports are found and the Usage API returns `400 InvalidParameter` about `groupBy`, follow the final `COST_SOURCE=cost_csv` result. Older versions requested seven grouping keys and [Oracle allows four](https://docs.oracle.com/en-us/iaas/Content/Billing/Concepts/costanalysisoverview.htm). The [function](function/func.py) only calls that API in `usage_api` mode. This error does not require a CSV policy change. Leave `usage_api` disabled if that check fails.

Record the Oracle report namespace used by preflight (default `bling`, or your confirmed `--report-namespace` value). This differs from your destination namespace `NS`. For a 404, check the profile, home region, [report namespace and source bucket](https://docs.oracle.com/en-us/iaas/Content/Billing/Tasks/list-cost-usage-report.htm) before reviewing permissions. Preflight cannot establish the deployed function's access.

### 3B. Create the application and private repository in the Console

1. Select the home region and FinOps compartment. Under **Developer Services → Functions → Applications → Create application**, enter `FinOpsX86`. Select **Generic_X86**, the approved VCN and a private subnet with service gateway access to Object Storage. [Create the application](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionscreatingapps.htm). If it already exists, verify its shape and network before reusing it.
2. Open **Developer Services → Container Registry → Create repository**. Use the same compartment, name it `finops/copyusagereport` and select **Private**. If it exists, check its visibility and tags. This is an OCI image repository, separate from the SCCA Git checkout.

#### Check one cost CSV before building

For `cost_csv`, run [check_cost_csv.py](scripts/check_cost_csv.py) from `finops/oci-finops-govcloud` on an approved machine in the home region. Use the same identity and report namespace as 3A. For example, on an authorized Compute VM run:

```bash
python3 -B scripts/check_cost_csv.py --auth instance_principal
```

For Cloud Shell use `--auth cloud_shell`. For a local profile use `--auth config --profile YOUR_PROFILE`. Supply `--report-namespace NAME` if you used it in preflight.

The check lists Oracle reports, selects the newest CSV created within seven days and last modified at least 24 hours ago, then downloads just that version and runs the collector's converter. It uses a private temporary directory and cleans up on normal completion or handled errors. Set `TMPDIR` to an approved location with space for both files. There are no OCI writes or function invocations. Object names, report rows and costs are omitted by default. Only use `--show-total` privately to check the raw sum of `cost/myCost` for a single-currency file.

| Result | Next action |
|---|---|
| `PASS` (exit 0) | Review the creation date and row count. Proceed to 3C. This tests one file under your identity. Verify function access and ingestion in step 7. |
| Exit 2 | No eligible file. Check publication dates if the seven-day window is empty. If recent files are still settling, retry after 24 hours from their last modification. |
| Exit 1 | Resolve the reported error or empty file. A 412 can mean the selected version changed during the check. Rerun to select again. Keep reports and sensitive diagnostics inside the approved environment. |

For step 2, an existing VM policy may help identify the Oracle reporting tenancy. Confirm the cross-tenancy target for your realm and verify the function dynamic group has its own access before relying on it.

### 3C. Build and push the image from a terminal

Use an approved Linux AMD64 builder with Docker or Podman and the same checkout. If you switched shells, restore the values from **Before you begin**. For example, in OC2 Gov East use `export REGION=us-langley-1`. Obtain `NS` from the destination bucket in step 1 or the CLI. On a VM using [instance principal authentication](https://docs.oracle.com/en-us/iaas/Content/Identity/Tasks/callingservicesfrominstances.htm), set `export OCI_CLI_AUTH=instance_principal` before the CLI namespace lookup. The Python auth flag applies only to preflight.

Check the directory and variables first. Stop if any file or value is missing, or the namespace differs from the destination bucket.

```bash
ls scripts/build_push.sh function/Dockerfile function/func.yaml
printf 'Region: %s\nDestination namespace: %s\n' "$REGION" "$NS"
```

Choose your installed engine. For [registry login](https://docs.oracle.com/en-us/iaas/Content/Registry/Tasks/registrypushingimagesusingthedockercli.htm), enter `<namespace>/<username>` or `<namespace>/<domain>/<username>` as applicable. Enter an OCI auth token at the password prompt. Keep the token out of commands, Git and build arguments.

```bash
export CONTAINER_ENGINE=docker  # use podman if installed instead
export REGISTRY="ocir.${REGION}.oci.oraclegovcloud.com"
"$CONTAINER_ENGINE" login "$REGISTRY"
```

After login succeeds, run [build_push.sh](scripts/build_push.sh) with **region, destination namespace, repository, tag**. The script builds [function/Dockerfile](function/Dockerfile) for `linux/amd64` and pushes the image. On restricted builders verify access to the base image, Oracle Linux package repositories for `dnf`, the Python package index and the destination registry. Use approved mirrors. Setting a Python index does not configure `dnf`. The script forwards `BASE_IMAGE` and `PIP_INDEX_URL` as build arguments if set, so use only credential-free values. If `1.0.2` already exists, replace it with an unused tag below and select that same tag in 3D.

```bash
bash scripts/build_push.sh "$REGION" "$NS" finops/copyusagereport 1.0.2
```

**Checkpoint.** Look for `Function image:` followed by the full image path. In `us-langley-1` it should read `ocir.us-langley-1.oci.oraclegovcloud.com/<namespace>/finops/copyusagereport:1.0.2`. Verify the tag appears in Container Registry before continuing. This script stops after the push.

### 3D. Create and configure the function in the Console

Open **Functions → Applications → FinOpsX86 → Functions** and select [Create from existing image](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionscreatingfunction-task.htm). Select the repository compartment, `finops/copyusagereport` and the tag from 3C. Name the function `copyusagereport`. Set **2048 MB** memory and **300 seconds** synchronous timeout to match [func.yaml](function/func.yaml). Create the function and record its **function OCID** for step 7.

Under the function's **Configuration**, enter each key and its actual value. The Console does not expand shell variables. Save and reopen the configuration to verify it.

| Key | Value to enter |
|---|---|
| `HOME_REGION` | Home region from 3A, for example `us-langley-1` |
| `TENANCY_OCID` | Your own tenancy OCID from `TENANCY` |
| `COST_SOURCE` | Only the value after `=` from 3A, for example `cost_csv` |
| `REPORT_NAMESPACE` | Oracle report namespace from 3A, normally `bling` for file sources |
| `DEST_NAMESPACE` | Your bucket namespace from `NS`, also used for the image path |
| `DEST_BUCKET` | `Cost_Usage_Reports` |

**Do not invoke the collector yet.** Configure failure alerts below, then complete steps 4–7. The live rule needs to be active before the first upload.

### 3E. Configure failure alerts before scheduling

[Scheduled functions run in detached mode](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsschedulingfunctions-about.htm). Step 9 monitors spending. Use a separate notification path for failed runs.

1. In **Notifications → Topics**, create `FinOpsCollectorFailures` in the dedicated FinOps compartment. Add an approved operations subscription and confirm it. Publish a non-sensitive test message and verify receipt. Failure records can contain error details.
2. In **Functions → Applications → FinOpsX86 → Logs**, choose **Function Invocation Logs → Enable Log**. Select the approved OCI Logging group and retention. [Function invocation logs](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsexportingfunctionlogfiles.htm) cover all functions in that application. Restrict access to report names and cost summaries.
3. Have IAM review the policy below. Oracle uses the **application principal** (`fnapp`) to [deliver detached invocation results](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsinvokingfunctions.htm). Replace `<FinOps>` with the topic compartment name or path and `<FinOps compartment OCID>` with the application compartment OCID. This example limits [Notifications access](https://docs.oracle.com/en-us/iaas/Content/Identity/policyreference/notificationpolicyreference.htm) to publishing. It covers applications and topics in the specified compartments, so use dedicated compartments.

```text
Allow any-user to use ons-topics in compartment <FinOps> where all {request.principal.type = 'fnapp', request.principal.compartment.id = '<FinOps compartment OCID>', request.permission = 'ONS_TOPIC_PUBLISH'}
```

4. Edit `copyusagereport`. In the detached invocation settings, set **Failure destination → Notifications** to `FinOpsCollectorFailures`. Check the detached timeout separately from the synchronous timeout. Save and reopen the function to verify the topic.
5. In an approved test environment, invoke a disposable test function in detached mode with the same destination and a controlled error. Match the invocation record in the logs with the received notification. A topic test alone only proves subscription delivery. The step 7 helper invokes synchronously and does not exercise this destination.

**Optional direct publishing.** Only if function code itself publishes messages, the `fnfunc` dynamic group from step 2 would also need the following grant. The current collector relies on the platform for delivery and does not need this additional grant.

```text
Allow dynamic-group dg-fn-copy-CUR-reports to use ons-topics in compartment <FinOps> where request.permission = 'ONS_TOPIC_PUBLISH'
```

**Next → Step 4.** Leave the daily schedule for [the end of step 7](#schedule-and-monitor-the-daily-run-after-the-manual-check).

## 4. Create a Log Analytics log group

Go to **Observability & Management → Log Analytics → Administration → Log Groups → Create Log Group**. Select the FinOps compartment and create `FinOps`. Record the Log Analytics group OCID. A service Logging group has a different OCID type. [Log group example][fig7]

## 5. Import the FOCUS parser and source

Download [FOCUS_OCI_GOV.zip](src/FOCUS_OCI_GOV.zip). In **Log Analytics → Administration → Import Configuration Content**, select the intact ZIP. Confirm the parser and source are both named `FOCUS_OCI`. [Import example][fig8]

## 6. Create the stream

Go to **Analytics & AI → Streaming → Stream Pools → Create Stream Pool**. Use an approved public service endpoint as required for [object collection](https://docs.oracle.com/en-us/iaas/log-analytics/doc/collect-logs-from-your-oci-object-storage-bucket.html). If required by the ATO, [select the approved Vault key when creating the pool](https://docs.oracle.com/en-us/iaas/Content/KeyManagement/Tasks/assigningkeys_topic-To_assign_a_key_to_a_new_stream_pool.htm) and confirm the service has key access. Create a dedicated stream inside that pool and set **stream retention to 48 hours**, as Oracle recommends for object collection. Retention of bucket objects and audit logs is configured separately. Record the **stream OCID**, separate from the pool OCID. [Stream pool example][fig9]

## 7. Create the Log Analytics object rule

From an authorized CLI session in `finops/oci-finops-govcloud`, fill in [Oracle’s rule fields](src/createFocusObjectRule.template.json). The helper writes the two JSON files locally and checks their realm and regional identifiers. It has no OCI calls. Only continue after it succeeds. Keep generated files in the approved environment.

```bash
python3 scripts/prepare.py --region "$REGION" --tenancy "$TENANCY" \
  --compartment "$COMPARTMENT" --namespace "$NS" \
  --log-group '<Log Analytics log group OCID>' --stream '<stream OCID>'
```

Review the generated rule. Run the following [OCI CLI command](https://docs.oracle.com/en-us/iaas/tools/oci-cli/latest/oci_cli_docs/cmdref/log-analytics/object-collection-rule/create.html) once.

```bash
oci log-analytics object-collection-rule create \
  --from-json "file://generated/$REGION/createFocusObjectRule.json" \
  --namespace-name "$NS" --region "$REGION"
```

Verify `FocusObjectRule` is active and its Events rule exists. With `REGION` still set to the home region, replace the placeholder with the function OCID from 3D and invoke once.

```bash
bash scripts/invoke.sh '<function OCID>'
```

Check `written` and the `Cost_Usage_Reports` bucket for the prefix matching the configured source.

| `COST_SOURCE` | Expected object prefix |
|---|---|
| `cost_csv` | `finops/cost_csv/` |
| `focus` | `finops/focus/` |
| `usage_api` | `finops/usage_api/` |

For CSV, preflight can find older files outside the default seven-day collection window. Check report dates if there are no candidates. Files modified within 24 hours are deferred by default (`too_new`). Repeating a successful run with unchanged data should increment `already_present` without adding objects. Verify the write and Log Analytics read in the bucket logs from step 1. A live rule processes new events. Avoid copying already ingested files again.

In **Log Explorer** choose the FinOps group, expand the time range to the last seven days and run:

```text
'Log Source' = FOCUS_OCI | stats count as records, sum(BilledCost) as billed
```

Compare the same period and currency against the input before relying on the dashboard.

### Schedule and monitor the daily run after the manual check

Under **copyusagereport → Schedules → Add schedule**, set a daily invocation. Confirm the manual run and ingestion succeeded before enabling this schedule. Follow [Oracle’s schedule permissions](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsschedulingfunctions-about.htm) for the specific schedule OCID. For a schedule-specific dynamic group named `FinOpsDaily`, use the matching rule and policy below in the dedicated compartment.

```text
ALL {resource.type='resourceschedule', resource.id='<schedule OCID>'}
```

```text
Allow dynamic-group FinOpsDaily to manage functions-family in compartment <FinOps>
```

If scheduling is unavailable, verify the manual run in step 7 and leave recurring operation unconfirmed. [Schedule example][fig6]

**Catch missed runs.** A schedule that never starts cannot send a failure record. After observing a normal cycle, configure a Monitoring absence alarm on `oci_faas` → `FunctionInvocationCount`, filtered by the collector’s `resourceId`. Allow one daily interval plus a delay margin. Confirm a scheduled invocation appears in the logs, since manual invocations can also satisfy the alarm. If an expected alert is missing, inspect [FunctionDetachedDeliveries](https://docs.oracle.com/en-us/iaas/Content/Functions/Reference/functionsmetrics.htm) for the failure destination’s status and error message where available.

### Backfill missing history

The function setting `LOOKBACK_DAYS` defaults to `7` and accepts `1` through `365`. For a 30-day backfill, set it to `30` in the function configuration before invoking. Keep the same source, bucket and log group. Check source availability and the collection rule first.

- `focus` scans UTC date folders from the lookback date through today. `cost_csv` filters by object creation time. Both defer recently modified files for `MIN_AGE_HOURS` (default 24).
- `usage_api` skips recent days according to `SETTLE_DAYS` (default 3). Keep the lookback at least that large.
- Run one invocation at a time until `remaining` is zero. Review `too_new`, `empty_days` and `changed_after_copy` separately. Verify ingestion and totals for the requested dates, then restore the normal lookback. A successful invocation can still leave gaps.

### Correct a previously loaded report

**Log Analytics appends records. Replaying data without first purging its original records can double-count spend.** A nonempty `changed_after_copy` lists source files whose current ETags differ from those recorded at copy time. The collector flags these files and skips replacement. Increasing the lookback alone will not refresh them.

1. Pause scheduled collection and wait for in-flight work to finish. Map the affected files to their destination objects and ingested records. Preserve the originals, ETags, counts and totals under the applicable retention rules.
2. Have an authorized administrator verify the scope in Log Explorer. Follow [Oracle’s purge procedure](https://docs.oracle.com/en-us/iaas/log-analytics/doc/manage-storage.html) with a precise query, compartment and cutoff. A cutoff alone can include unrelated logs. If the affected rows cannot be isolated or deletion is prohibited, stop and use an isolated rebuild with separate reporting scope.
3. Verify the approved purge completed **before replay**. The collector skips existing destination keys. After checking retention and holds, have the storage administrator remove only the corresponding staged copies from the active bucket so the next run can create fresh objects. Keep the collector’s permissions unchanged.
4. Ensure the lookback includes the affected reports. Invoke once, confirm new object events and reconcile the reloaded period against the source. Restore the usual window and resume scheduling only after the totals agree.

## 8. Import the FOCUS dashboard

Download `generated/<region>/FinOps_final.json` from step 7. In **Observability & Management → Management Dashboards → Import dashboards**, select that file and the FinOps compartment. The [template](src/FinOps_final.template.json) needs the real tenancy, compartment and region before import. Confirm all 11 tiles resolve, including both cost-by-compartment queries. USD labels assume USD billing. [Dashboard import][fig10]

## 9. Create the alert

In **Log Analytics → Administration → Detection Rules → Create**, use the saved search `FO_Total_Overage`. Choose your metric namespace and metric name and review the Console’s recommended publishing permissions. Confirm that the input has populated overage data. [Detection rule][fig11] · [Metric configuration][fig12]

Allow a daily collection cycle for metric publication. In **Monitoring → Alarm Definitions → Create Alarm**, choose this metric, set a positive-overage threshold, and select an approved Notifications topic. Confirm the subscription and verify delivery before relying on the alert. [Alarm example][fig13]

## If Oracle does not publish FOCUS files in your tenancy

Use one confirmed source from step 3A. The parser and dashboard remain the same for converted CSV reports. Use a clean bucket and separate log group when changing an existing feed to avoid duplicate spend.

- `cost_csv` converts Oracle proprietary cost reports to the same parser layout. It uses the report access policy from step 2.
- `usage_api` provides daily summaries without resource IDs or tags. Replace the report endorsement with `Allow dynamic-group dg-fn-copy-CUR-reports to read usage-report in tenancy`. This fallback cannot reliably reproduce detailed overage metrics. Reconcile snapshots against Cost Analysis.

Version `1.0.2` uses `service,compartmentName,unit` in preflight and by default in the function. COST queries include currency automatically. Compartment grouping uses depth 6. SKU, region and compartment ID details can be absent and repeated compartment names can combine. Remove any old seven-key `USAGE_GROUP_BY` override before using this fallback. A function override accepts 1–4 distinct keys and does not affect preflight.

## Verification and source

Run `scripts/check.sh` for offline tests. Validate IAM, service availability, image startup, actual report access, parsing, totals and alerts separately in each realm. No live government deployment is implied.

Oracle’s [original assets and figures](https://github.com/oracle-quickstart/oci-o11y-solutions/tree/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files) are the reference. The included parser uses sanitized samples. The dashboard preserves the saved-search fixes and accepts government identifiers. See [UPL 1.0](LICENSE.txt).

[fig1]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image1.png
[fig2]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image2.png
[fig3]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image3.png
[fig4]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image4.png
[fig6]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image6.png
[fig7]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image7.png
[fig8]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image8.png
[fig9]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image9.png
[fig10]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image10.png
[fig11]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image11.png
[fig12]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image12.png
[fig13]: https://github.com/oracle-quickstart/oci-o11y-solutions/blob/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files/images/image13.png
