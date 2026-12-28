# Mastering Cloud Cost Control with OCI Log Analytics in OC2 and OC3

Follow the nine steps in [Oracle’s FinOps walkthrough](https://github.com/oracle-quickstart/oci-o11y-solutions/tree/d061a18e79e236919e8e86bd444fbd6b97e017de/knowledge-content/FinOps/files) for **one tenancy in its home region**. The Console creates and manages the resources. Cloud Shell prepares the import files and runs the object collection command. A daily function copies FOCUS reports into a private bucket. Object events reach Log Analytics through a dedicated stream, then feed the dashboard and alert.

[Architecture][fig3] · [Dashboard][fig1] · [Overage alert][fig2]

## Before you begin

- Choose the home region in both the Console and CLI. Repeat the entire walkthrough independently in each realm. Keep the function, bucket, stream, Log Analytics group and dashboard together in one dedicated compartment.
- Confirm Log Analytics is onboarded and the services are authorized for this workload. **Live object collection requires a stream with a public endpoint.** A private stream endpoint is unsupported. If your boundary forbids that endpoint, stop before provisioning. Keep the bucket private and use a private function subnet with a service gateway to regional Oracle services.
- Use an approved workstation or Cloud Shell with OCI CLI, the OCI Python SDK and Python 3.9+. Run commands from `finops/oci-finops-govcloud` in a local checkout. Use an approved Linux AMD64 container builder for the function.
- Confirm native reports in **Billing & Cost Management → Cost and Usage Reports → FOCUS Reports**. Availability in government realms needs to be verified per tenancy. Only the function writes report objects. This guide does not transfer data between customer tenancies or realms.

| Realm | Supported region identifiers |
|---|---|
| [OC2](https://docs.oracle.com/en-us/iaas/Content/gov-cloud/govfedramp.htm) | `us-langley-1`, `us-luke-1` |
| [OC3](https://docs.oracle.com/en-us/iaas/Content/gov-cloud/govfeddod.htm) | `us-gov-ashburn-1`, `us-gov-chicago-1`, `us-gov-phoenix-1` |

Set these values in the shell you will use throughout. Replace all angle-bracket fields before running commands.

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

Use the [single-tenancy deployment scenario](https://github.com/mikarinneoracle/oci_usage_reports#deployment-scenarios) linked by Oracle. This directory supplies the government-compatible [copyusagereport function](function/) and uses the in-realm registry. Skip the upstream installer that creates its own networking and IAM.

Check the source from the home region. This read-only check uses your operator identity. A successful listing cannot prove the function’s access.

```bash
python3 scripts/preflight.py --auth cloud_shell
```

For a local OCI profile, use `--auth config --profile YOUR_PROFILE`. Oracle’s [cost report examples](https://docs.oracle.com/en-us/iaas/Content/Billing/Tasks/list-cost-usage-report.htm) use the namespace `bling` and your tenancy OCID as the source bucket name. If the Console shows another namespace, supply `--report-namespace NAME` and use that same value in the function. A 404 can indicate missing access or a missing resource. Check the profile, home region, namespace and bucket before reviewing IAM. Exit 1 means stop. Exit 2 means report access is unresolved. Do not automatically switch sources.

In **Developer Services → Functions → Applications**, create `FinOpsX86` using the x86 shape and the private subnet. Confirm access to Object Storage through the service gateway. In **Container Registry**, create a private repository named `finops/copyusagereport`. Sign in to the regional registry using your approved credentials. Use approved image and package mirrors on restricted builders. Keep credentials out of build arguments.

```bash
export REGISTRY="ocir.$REGION.oci.oraclegovcloud.com"
export CONTAINER_ENGINE=docker  # or podman
"$CONTAINER_ENGINE" login "$REGISTRY"
scripts/build_push.sh "$REGION" "$NS" finops/copyusagereport 1.0.1
```

In **FinOpsX86 → Create function**, choose **existing image**, select the image just pushed, name the function `copyusagereport`, set memory to 2048 MB and timeout to 300 seconds. Under **Configuration**, add the following literal values. Resolve shell variables before pasting.

| Key | Value |
|---|---|
| `HOME_REGION` | Value of `$REGION` |
| `TENANCY_OCID` | Value of `$TENANCY` |
| `COST_SOURCE` | `focus` |
| `REPORT_NAMESPACE` | Confirmed Oracle source namespace |
| `DEST_NAMESPACE` | Value of `$NS` |
| `DEST_BUCKET` | `Cost_Usage_Reports` |

### Configure failure alerts before scheduling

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

### Schedule and monitor the daily run

Under **copyusagereport → Schedules → Add schedule**, set a daily invocation. Set the first run after step 7 so the live rule sees the first upload. Follow [Oracle’s schedule permissions](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsschedulingfunctions-about.htm) for the specific schedule OCID. For a schedule-specific dynamic group named `FinOpsDaily`, use the matching rule and policy below in the dedicated compartment.

```text
ALL {resource.type='resourceschedule', resource.id='<schedule OCID>'}
```

```text
Allow dynamic-group FinOpsDaily to manage functions-family in compartment <FinOps>
```

If scheduling is unavailable, verify the manual run in step 7 and leave recurring operation unconfirmed. [Schedule example][fig6]

**Catch missed runs.** A schedule that never starts cannot send a failure record. After observing a normal cycle, configure a Monitoring absence alarm on `oci_faas` → `FunctionInvocationCount`, filtered by the collector’s `resourceId`. Allow one daily interval plus a delay margin. Confirm a scheduled invocation appears in the logs, since manual invocations can also satisfy the alarm. If an expected alert is missing, inspect [FunctionDetachedDeliveries](https://docs.oracle.com/en-us/iaas/Content/Functions/Reference/functionsmetrics.htm) for the failure destination’s status and error message where available.

## 4. Create a Log Analytics log group

Go to **Observability & Management → Log Analytics → Administration → Log Groups → Create Log Group**. Select the FinOps compartment and create `FinOps`. Record the Log Analytics group OCID. A service Logging group has a different OCID type. [Log group example][fig7]

## 5. Import the FOCUS parser and source

Download [FOCUS_OCI_GOV.zip](src/FOCUS_OCI_GOV.zip). In **Log Analytics → Administration → Import Configuration Content**, select the intact ZIP. Confirm the parser and source are both named `FOCUS_OCI`. [Import example][fig8]

## 6. Create the stream

Go to **Analytics & AI → Streaming → Stream Pools → Create Stream Pool**. Use an approved public service endpoint as required for [object collection](https://docs.oracle.com/en-us/iaas/log-analytics/doc/collect-logs-from-your-oci-object-storage-bucket.html). If required by the ATO, [select the approved Vault key when creating the pool](https://docs.oracle.com/en-us/iaas/Content/KeyManagement/Tasks/assigningkeys_topic-To_assign_a_key_to_a_new_stream_pool.htm) and confirm the service has key access. Create a dedicated stream inside that pool and set **stream retention to 48 hours**, as Oracle recommends for object collection. Retention of bucket objects and audit logs is configured separately. Record the **stream OCID**, separate from the pool OCID. [Stream pool example][fig9]

## 7. Create the Log Analytics object rule

From Cloud Shell in this directory, fill in [Oracle’s rule fields](src/createFocusObjectRule.template.json). The helper writes the two JSON files locally and checks their realm and regional identifiers. It has no OCI calls. Only continue after it succeeds. Keep generated files in the approved environment.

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

Verify `FocusObjectRule` is active and its Events rule exists. Invoke the function in the same region with `scripts/invoke.sh '<function OCID>'`. Check that `written` lists objects under `finops/focus/`. Files less than 24 hours old are deferred by default. Repeating the run with unchanged data should increment `already_present` without adding objects. A live rule processes new events. Avoid copying already ingested files again.

In **Log Explorer** choose the FinOps group, expand the time range to the last seven days and run:

```text
'Log Source' = FOCUS_OCI | stats count as records, sum(BilledCost) as billed
```

Compare the same period and currency against the input before relying on the dashboard.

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

The standard path above uses native FOCUS. If required, choose exactly one alternative after confirming availability. Use a clean bucket and separate log group when changing an existing feed to avoid duplicate spend.

- `cost_csv` converts Oracle proprietary cost reports to the same parser layout. It uses the report access policy from step 2.
- `usage_api` provides daily summaries without resource IDs or tags. Replace the report endorsement with `Allow dynamic-group dg-fn-copy-CUR-reports to read usage-report in tenancy`. This fallback cannot reliably reproduce detailed overage metrics. Reconcile snapshots against Cost Analysis.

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
