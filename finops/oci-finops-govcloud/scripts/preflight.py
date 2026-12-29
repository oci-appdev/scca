#!/usr/bin/env python3
"""Read-only checks to run BEFORE deploying. Tells you which cost_source your tenancy can use.

    python3 scripts/preflight.py --auth cloud_shell
    python3 scripts/preflight.py --auth config --profile OC2

Creates and changes nothing, and never recommends an IAM change because of a 404.

Exit codes:
  0  a cost source works, and nothing about it is in doubt
  1  no cost source works, or the region and tenancy do not match
  2  a fallback works, but why the better reports could not be read is unresolved
"""
import argparse
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "function"))
from gov_regions import GOV_REGIONS
from collector import DEFAULT_GROUP_BY, usage_options

# DOCUMENTED CANDIDATES. Oracle publishes these for Fusion usage reports, not for infrastructure
# cost reports: https://docs.oracle.com/en-us/iaas/Content/fusion-applications/usage-metrics.htm
# (page updated 2026-12-18). Used here only to compare with policies that already exist.
USAGE_REPORT_TENANCY = {
    "oc2": "ocid1.tenancy.oc2..aaaaaaaa4vlmnfgntxkw6nrozdzlwupdfoat6a26jzdzilo4cpsou6jv6trq",
    "oc3": "ocid1.tenancy.oc3..aaaaaaaae6uo6t2m4jatxsnrrproaf6y6vrjurxzdyh3yxf3cqdddywjedtq",
}

DEFINE = re.compile(r"^\s*define\s+tenancy\s+(\S+)\s+as\s+(ocid1\.tenancy\.\S+)", re.I)
ENDORSE = re.compile(r"^\s*endorse\s+(.+?)\s+to\s+(.+?)\s+in\s+(?:(any-tenancy)|tenancy\s+(\S+))", re.I)
OBJECT_ACCESS = re.compile(r"\{[^}]*OBJECT_|\b(read|use|manage)\s+(objects|object-family|all-resources)\b", re.I)


def realm_of(ocid):
    parts = (ocid or "").split(".")
    return parts[2] if len(parts) > 3 else ""


def recommend(found):
    """found: {source: bool}. Best detail first."""
    for source in ("focus", "cost_csv", "usage_api"):
        if found.get(source):
            return source
    return None


def object_endorsements(policies):
    """[(policy name, subject, target tenancy OCID)] for every active cross-tenancy object read."""
    out = []
    for policy in policies:
        if getattr(policy, "lifecycle_state", "ACTIVE") != "ACTIVE":
            continue
        statements = policy.statements or []
        names = {m[1].lower(): m[2] for m in map(DEFINE.match, statements) if m}
        for match in filter(None, map(ENDORSE.match, statements)):
            if OBJECT_ACCESS.search(match[2]):
                target = "any-tenancy" if match[3] else names.get(match[4].lower(), "undefined")
                out.append((policy.name, match[1], target))
    return out


def diagnose(realm, region, home, report_namespace, own_namespace, errors, endorsements):
    """Work out why the report bucket could not be read. Pure: no calls, no side effects.

    home: None when it could not be read. errors: [(status, code)].
    endorsements: None when policies could not be listed.
    Returns (cause, [(state, text)]). The realm itself was already checked by the caller.
    """
    lines = [("ok", f"realm: region and tenancy are both {realm}")]
    cause = None

    if home is None:
        lines.append(("?", "home region: could not be read, so the bucket may be in another region"))
        cause = "home_region_unknown"
    else:
        lines.append(("ok", f"home region: reports were requested from {home}"))

    other = sorted({f"{status} {code}" for status, code in errors if status != 404})
    if other:
        lines.append(("FAIL", f"service: {', '.join(other)} is not a 404; fix credentials or retry before reading more into it"))
        return "service", lines

    if own_namespace and report_namespace == own_namespace:
        lines.append(("FAIL", f"namespace: {report_namespace} is your own; reports sit in one Oracle owns"))
        return "namespace", lines
    if any(code == "NamespaceNotFound" for _, code in errors):
        lines.append(("?", f"namespace: the service answered NamespaceNotFound for {report_namespace}, which Oracle also uses for 'not authorized'"))
        cause = cause or "namespace_unconfirmed"
    else:
        lines.append(("?", f"namespace: {report_namespace} was not rejected by name, but is not proven either; compare a report's download link in the Console"))

    lines.append(("?", "bucket: the name is your tenancy OCID, as documented; a 404 does not show whether it exists. In a child tenancy, repeat this in the parent"))

    if endorsements is None:
        lines.append(("?", "authorization: could not list root policies, so this is unknown"))
    else:
        candidate = USAGE_REPORT_TENANCY.get(realm)
        targets = {target for _, _, target in endorsements}
        for policy, subject, target in endorsements:
            lines.append(("INFO", f"authorization: policy {policy} endorses {subject} for {target}"))
        if targets & {candidate, "any-tenancy"}:
            lines.append(("?", "authorization: a matching endorsement exists; check that your user is in it"))
            cause = cause or "endorsed_but_unreadable"
        elif endorsements:
            lines.append(("?", "authorization: no endorsement targets the documented candidate for this realm"))
            cause = cause or "endorsement_mismatch"
        else:
            lines.append(("?", "authorization: no endorsement for objects in another tenancy. One possible cause, not proof: administrators may not need one"))
            cause = cause or "no_endorsement"
    return cause or "undetermined", lines


NEXT_STEP = {
    "home_region_unknown": "get read access to region subscriptions, then run this again.",
    "service": "resolve the service error, then run this again.",
    "namespace": "pass Oracle's report namespace with --report-namespace.",
    "namespace_unconfirmed": "confirm the namespace in the Console and pass it with --report-namespace.",
}
DEFAULT_NEXT_STEP = ("run this again as a tenancy administrator. If that works, the reports exist and the gap is "
                     "authorization. If it does not, open an Oracle SR. No IAM change is justified yet.")


def connect(args):
    import oci
    if args.auth == "config":
        config = oci.config.from_file(args.config_file, args.profile)
        return config, {}
    if args.auth == "cloud_shell":
        config = oci.config.from_file(os.environ["OCI_CONFIG_FILE"], os.environ.get("OCI_CONFIG_PROFILE", "DEFAULT"))
        with open(config["delegation_token_file"], encoding="utf-8") as handle:
            signer = oci.auth.signers.InstancePrincipalsDelegationTokenSigner(delegation_token=handle.read().strip())
        return {"region": config.get("region", signer.region), "tenancy": config["tenancy"]}, {"signer": signer}
    signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
    return {"region": signer.region, "tenancy": signer.tenancy_id}, {"signer": signer}


def say(state, text):
    print(f"[{state:^4}] {text}")


def attempt(label, action):
    """Run one probe. Returns (value, None), or (None, (status, code)) after printing the error."""
    try:
        return action(), None
    except Exception as exc:  # every probe is independent; report and go on
        status, code = getattr(exc, "status", None), getattr(exc, "code", None) or type(exc).__name__
        say("FAIL", f"{label}: {status or ''} {code} {str(getattr(exc, 'message', exc))[:160]}")
        return None, (status, code)


def probe_reports(store, namespace, tenancy, now):
    """({source: bool}, [errors])"""
    # A whole week, so one missing day does not read as "no FOCUS here".
    week = [f"FOCUS Reports/{now - timedelta(days=back):%Y/%m/%d}/" for back in range(1, 8)]
    found, errors = {}, []
    for source, label, prefixes in (("focus", "FOCUS Reports/, last week", week),
                                    ("cost_csv", "reports/cost-csv/", ["reports/cost-csv/"])):
        found[source], error = False, None
        for prefix in prefixes:
            page, error = attempt(f"{source} reports", lambda p=prefix: store.list_objects(namespace, tenancy, prefix=p, limit=5).data)
            if error:
                errors.append(error)
                break
            if any(o.name.endswith((".csv", ".csv.gz")) for o in page.objects or []):
                found[source] = True
                break
        if not error:
            say("ok" if found[source] else "none", f"{source}: {'reports found' if found[source] else 'readable, but no reports'} ({label})")
    return found, errors


def add_auth_arguments(parser):
    parser.add_argument("--auth", choices=("cloud_shell", "config", "instance_principal"), default="config")
    parser.add_argument("--profile", default="DEFAULT")
    parser.add_argument("--config-file", default="~/.oci/config")
    parser.add_argument("--report-namespace", default="bling", help="namespace that holds Oracle's cost reports")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_auth_arguments(parser)
    args = parser.parse_args()

    import oci
    config, extra = connect(args)
    region, tenancy = config["region"], config["tenancy"]

    realm = GOV_REGIONS.get(region)
    if not realm or realm_of(tenancy) != realm:
        say("FAIL", f"region {region} is {realm or 'not an OC2/OC3 region'}, tenancy is {realm_of(tenancy) or 'unreadable'}. Wrong profile? Nothing else was checked.")
        return 1
    say("ok", f"region {region} and the tenancy are both {realm}")

    identity = oci.identity.IdentityClient(config, **extra)
    subs, _ = attempt("region subscriptions", lambda: identity.list_region_subscriptions(tenancy).data)
    home = next((s.region_name for s in subs or [] if s.is_home_region), None)
    if home is None:
        say("WARN", f"home region unknown; trying {region}")
    elif home != region:
        say("WARN", f"home region is {home}; deploy there, because cost data lives in the home region")
    else:
        say("ok", f"home region is {home}")
    if home and GOV_REGIONS.get(home) != realm:
        say("FAIL", "home region is outside the selected realm")
        return 1
    home_config = dict(config, region=home or region)

    store = oci.object_storage.ObjectStorageClient(home_config, **extra)
    own_namespace, _ = attempt("Object Storage namespace", lambda: store.get_namespace().data)
    now = datetime.now(timezone.utc)
    found, errors = probe_reports(store, args.report_namespace, tenancy, now)

    usage = oci.usage_api.UsageapiClient(home_config, **extra)
    day = datetime(now.year, now.month, now.day, tzinfo=timezone.utc)
    details = oci.usage_api.models.RequestSummarizedUsagesDetails(
        tenant_id=tenancy, time_usage_started=day - timedelta(days=5), time_usage_ended=day - timedelta(days=4),
        granularity="DAILY", query_type="COST",
        **usage_options(DEFAULT_GROUP_BY.split(",")))
    reply, _ = attempt("Usage API", lambda: usage.request_summarized_usages(details, limit=10).data)
    found["usage_api"] = bool(reply and reply.items)
    if reply is not None:
        say("ok" if found["usage_api"] else "none", f"usage_api: {len(reply.items or [])} sample row(s)")

    if own_namespace:
        analytics = oci.log_analytics.LogAnalyticsClient(config, **extra)
        info, _ = attempt("Log Analytics", lambda: analytics.get_namespace(own_namespace).data)
        if info is not None:
            say("ok" if info.is_onboarded else "FAIL", f"Log Analytics onboarded: {info.is_onboarded}")
    _, error = attempt("Resource Scheduler", lambda: oci.resource_scheduler.ScheduleClient(
        config, **extra).list_schedules(compartment_id=tenancy, limit=1))
    if error:
        say("INFO", "  if this is not a permission gap, check regional availability before adding a schedule")
    else:
        say("ok", "Resource Scheduler answers in this region")

    choice = recommend(found)
    # A working better source makes a failed lesser one irrelevant.
    unresolved = bool(errors) and choice not in ("focus", "cost_csv")
    if unresolved:
        print("\nWhy the report bucket could not be read:")
        policies, _ = attempt("root policies", lambda: oci.pagination.list_call_get_all_results(identity.list_policies, tenancy).data)
        endorsements = None if policies is None else object_endorsements(policies)
        cause, lines = diagnose(realm, region, home, args.report_namespace, own_namespace, errors, endorsements)
        for state, text in lines:
            say(state, text)
        print(f"Finding: {cause}. Next: {NEXT_STEP.get(cause, DEFAULT_NEXT_STEP)}")

    print()
    if not choice:
        print("No usable cost source yet.")
        return 1
    print(f'COST_SOURCE={choice}' + ("   # provisional: report access is unresolved" if unresolved else ""))
    return 2 if unresolved else 0


if __name__ == "__main__":
    sys.exit(main())
