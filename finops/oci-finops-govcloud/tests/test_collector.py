import contextlib
import csv
import gzip
import io
import json
import pathlib
import re
import sys
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "function"), str(ROOT / "scripts")]

import preflight  # noqa: E402
from collector import Collector, ConfigError, NoSourceData, Settings  # noqa: E402
from focus_schema import FOCUS_COLUMNS, SchemaError, money  # noqa: E402

NOW = datetime(2026, 3, 10, 12, 0, tzinfo=timezone.utc)
TENANT = "ocid1.tenancy.oc2..aaaa"


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.status = status


class Store:
    """In-memory Object Storage with the calls and failure modes the collector relies on."""

    def __init__(self, page_size=2):
        self.objects, self.page_size, self.puts, self.gets = {}, page_size, 0, 0

    def add(self, name, body, age_hours=48, etag="e1"):
        when = NOW - timedelta(hours=age_hours)
        self.objects[name] = NS(name=name, body=body, etag=etag, time_created=when, time_modified=when, meta={})

    def list_objects(self, ns, bucket, prefix="", start=None, fields=None):
        names = sorted(n for n in self.objects if n.startswith(prefix) and (start is None or n >= start))
        page, rest = names[:self.page_size], names[self.page_size:]
        return NS(data=NS(objects=[self.objects[n] for n in page], next_start_with=rest[0] if rest else None))

    def get_object(self, ns, bucket, name):
        self.gets += 1
        body = self.objects[name].body
        return NS(data=NS(raw=NS(stream=lambda size, decode_content: (body[i:i + 7] for i in range(0, len(body), 7)))))

    def head_object(self, ns, bucket, name):
        return NS(headers={f"opc-meta-{k}": v for k, v in self.objects[name].meta.items()})

    def put_object(self, ns, bucket, name, body, if_none_match=None, content_type=None, opc_meta=None):
        assert if_none_match == "*"
        if name in self.objects:
            raise HttpError(412)
        self.puts += 1
        self.add(name, body.read())
        self.objects[name].meta = opc_meta


def settings(source, **extra):
    cfg = {"COST_SOURCE": source, "TENANCY_OCID": TENANT, "TENANCY_NAME": "agency",
           "DEST_NAMESPACE": "ns", "DEST_BUCKET": "b", **extra}
    return Settings.from_config(cfg)


def gz(rows):
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows(rows)
    return gzip.compress(text.getvalue().encode())


def read(store, name):
    return list(csv.DictReader(io.StringIO(gzip.decompress(store.objects[name].body).decode())))


def focus_row(**values):
    base = {"ChargePeriodStart": "2026-03-08T01:00Z", "ChargePeriodEnd": "2026-03-08T02:00Z",
            "BilledCost": "1.5", "ServiceName": "COMPUTE", "SubAccountId": TENANT}
    base.update(values)
    return [base.get(c, "") for c in FOCUS_COLUMNS]


COST_HEADER = ["lineItem/referenceNo", "lineItem/tenantId", "lineItem/intervalUsageStart", "lineItem/intervalUsageEnd",
               "product/service", "product/compartmentId", "product/compartmentName", "product/region",
               "product/availabilityDomain", "product/resourceId", "usage/billedQuantity",
               "usage/billedQuantityOverage", "cost/subscriptionId", "cost/productSku", "product/Description",
               "cost/unitPrice", "cost/unitPriceOverage", "cost/myCost", "cost/myCostOverage", "cost/currencyCode",
               "cost/billingUnitReadable", "cost/skuUnitDescription", "cost/overageFlag", "lineItem/isCorrection",
               "lineItem/backreferenceNo", "tags/Finance.CostCenter", "tags/Ops.Note"]


def cost_row(cost="2.25", tenant=TENANT, note="", start="2026-02-28T23:00Z", end="2026-03-01T00:00Z", ref="r1", back=""):
    return [ref, tenant, start, end, "BLOCK_STORAGE", "ocid1.compartment.oc2..c", "prod, east", "us-langley-1", "AD-1",
            "ocid1.volume.oc2.us-langley-1.x", "10", "", "123", "B1", "Block Volume", "0.225", "", cost, "", "USD",
            "ONE GiB MONTH", "GB Months", "N", "true" if back else "false", back, "42", note]


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.src, self.dst = Store(), Store()

    def run_it(self, source="focus", **extra):
        return Collector(settings(source, **extra), self.src, self.dst, now=NOW).run()

    def test_matching_file_is_copied_byte_for_byte_once(self):
        body = gz([FOCUS_COLUMNS, focus_row(), focus_row(BilledCost="-0.5")])
        self.src.add("FOCUS Reports/2026/03/08/a-00001.csv.gz", body)
        first = self.run_it()
        self.assertEqual(first.written, ["finops/focus/2026/03/08/a-00001.csv.gz"])
        self.assertEqual(self.dst.objects[first.written[0]].body, body)
        self.assertEqual((first.rows, first.billed_cost), (2, Decimal("1.0")))
        second = self.run_it()
        self.assertEqual((second.written, second.already_present, self.dst.puts), ([], 1, 1))

    def test_late_file_for_an_old_day_is_picked_up(self):
        self.src.add("FOCUS Reports/2026/03/04/a.csv.gz", gz([FOCUS_COLUMNS, focus_row()]))
        self.run_it()
        self.src.add("FOCUS Reports/2026/03/04/b.csv.gz", gz([FOCUS_COLUMNS, focus_row()]))
        self.assertEqual(self.run_it().written, ["finops/focus/2026/03/04/b.csv.gz"])

    def test_reordered_and_renamed_header_is_normalised(self):
        header = ["InvoiceIssuerName" if c == "InvoiceIssuer" else c for c in reversed(FOCUS_COLUMNS)] + ["NewColumn"]
        row = list(reversed(focus_row(InvoiceIssuer="Oracle", oci_CompartmentName="prod"))) + ["x"]
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", gz([header, row]))
        out = read(self.dst, self.run_it().written[0])[0]
        self.assertEqual(tuple(out), tuple(FOCUS_COLUMNS))
        self.assertEqual((out["InvoiceIssuer"], out["oci_CompartmentName"], out["BilledCost"]), ("Oracle", "prod", "1.5"))

    def test_multi_line_cell_forces_a_rewrite(self):
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", gz([FOCUS_COLUMNS, focus_row(Tags="a\nb")]))
        name = self.run_it().written[0]
        self.assertEqual(gzip.decompress(self.dst.objects[name].body).count(b"\n"), 2)

    def test_wrong_schema_and_short_row_fail_loudly(self):
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", gz([["a", "b"], ["1", "2"]]))
        with self.assertRaisesRegex(SchemaError, "not a FOCUS report"):
            self.run_it()
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", gz([FOCUS_COLUMNS, ["x"]]))
        with self.assertRaisesRegex(SchemaError, "expected 49"):
            self.run_it()
        self.assertEqual(self.dst.puts, 0)

    def test_truncated_gzip_is_not_loaded(self):
        body = gz([FOCUS_COLUMNS] + [focus_row(ResourceId=str(i)) for i in range(500)])
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", body[:-20])
        with self.assertRaises(SchemaError):
            self.run_it()
        self.assertEqual(self.dst.puts, 0)

    def test_no_reports_is_an_error_not_a_quiet_success(self):
        with self.assertRaisesRegex(NoSourceData, "commercial realms only"):
            self.run_it()

    def test_fresh_file_waits(self):
        self.src.add("FOCUS Reports/2026/03/10/a.csv.gz", gz([FOCUS_COLUMNS, focus_row()]), age_hours=2)
        result = self.run_it()
        self.assertEqual((result.too_new, result.written), (1, []))

    def test_source_changed_after_copy_is_reported_not_reloaded(self):
        name = "FOCUS Reports/2026/03/08/a.csv.gz"
        self.src.add(name, gz([FOCUS_COLUMNS, focus_row()]))
        self.run_it()
        self.src.add(name, gz([FOCUS_COLUMNS, focus_row(BilledCost="9")]), etag="e2")
        result = self.run_it()
        self.assertEqual((result.changed_after_copy, result.written), ([name], []))

    def test_second_source_is_refused(self):
        self.src.add("FOCUS Reports/2026/03/08/a.csv.gz", gz([FOCUS_COLUMNS, focus_row()]))
        self.run_it()
        self.src.add("reports/cost-csv/1.csv.gz", gz([COST_HEADER, cost_row()]))
        with self.assertRaisesRegex(ConfigError, "double-count"):
            self.run_it("cost_csv")
        self.assertEqual(len(self.run_it("cost_csv", ALLOW_SOURCE_SWITCH="true").written), 1)

    def test_time_budget_resumes_next_run(self):
        for i in range(5):
            self.src.add(f"FOCUS Reports/2026/03/08/{i}.csv.gz", gz([FOCUS_COLUMNS, focus_row()]))
        ticks = iter(range(0, 10_000, 100))
        first = Collector(settings("focus"), self.src, self.dst, now=NOW, clock=lambda: next(ticks)).run()
        self.assertEqual((len(first.written), first.remaining), (2, 3))
        self.assertEqual(len(self.run_it().written), 3)


class CostCsvTests(unittest.TestCase):
    def convert(self, *rows):
        src, dst = Store(), Store()
        src.add("reports/cost-csv/0001.csv.gz", gz([COST_HEADER, *rows]))
        result = Collector(settings("cost_csv"), src, dst, now=NOW).run()
        return result, read(dst, result.written[0])

    def test_mapping(self):
        result, (row, child) = self.convert(cost_row(note='say "hi"\nthere'), cost_row(cost="1E-7", tenant="ocid1.tenancy.oc2..child"))
        self.assertEqual(result.billed_cost, Decimal("2.2500001"))
        self.assertEqual((row["BilledCost"], row["oci_AttributedCost"], row["oci_AttributedUsage"]), ("2.25", "2.25", "10"))
        self.assertEqual((row["BillingPeriodStart"], row["BillingPeriodEnd"]), ("2026-02-01T00:00:00.000Z", "2026-02-28T23:59:59.999Z"))
        self.assertEqual((row["ChargePeriodStart"], row["ResourceType"], row["SkuId"]), ("2026-02-28T23:00Z", "volume", "B1"))
        self.assertEqual(json.loads(row["Tags"]), {"Finance.CostCenter": "42", "Ops.Note": 'say "hi"\nthere'})
        self.assertEqual((row["SubAccountName"], child["SubAccountName"]), ("agency", "ocid1.tenancy.oc2..child"))
        self.assertEqual(child["BilledCost"], "0.0000001")

    def test_correction_keeps_its_back_reference(self):
        _, rows = self.convert(cost_row(), cost_row(cost="-2.25", ref="r2", back="r1"))
        self.assertEqual((rows[1]["BilledCost"], rows[1]["oci_BackReferenceNumber"]), ("-2.25", "r1"))

    def test_bad_amount_stops_the_load(self):
        for bad in ("n/a", "NaN"):
            with self.assertRaises(SchemaError):
                self.convert(cost_row(cost=bad))


class UsageApiTests(unittest.TestCase):
    @staticmethod
    def item(**values):
        base = dict.fromkeys("ad computed_amount computed_quantity currency compartment_id compartment_name overages_flag "
                             "region resource_id service sku_name sku_part_number subscription_id tenant_id tenant_name "
                             "unit attributed_cost attributed_usage".split())
        base.update(values)
        return NS(**base)

    def test_only_settled_days_each_once(self):
        dst, asked = Store(), []

        def query(start, end):
            asked.append((start.date().isoformat(), end - start))
            yield self.item(service="COMPUTE", computed_amount=1e-07, computed_quantity=24.0, currency="USD", overages_flag="Y")

        run = lambda: Collector(settings("usage_api"), None, dst, query, now=NOW).run()
        result = run()
        self.assertEqual([d for d, _ in asked], ["2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06", "2026-03-07"])
        self.assertTrue(all(span == timedelta(days=1) for _, span in asked))
        row = read(dst, result.written[0])[0]
        self.assertEqual((row["BilledCost"], row["oci_CostOverage"], row["SubAccountName"]), ("0.0000001", "0.0000001", "agency"))
        self.assertEqual((row["ChargePeriodStart"], row["ChargePeriodEnd"]), ("2026-03-03T00:00Z", "2026-03-04T00:00Z"))
        self.assertEqual((run().already_present, len(asked)), (5, 5))

    def test_empty_day_is_retried_and_all_empty_is_an_error(self):
        dst = Store()
        with self.assertRaises(NoSourceData):
            Collector(settings("usage_api"), None, dst, lambda s, e: iter(()), now=NOW).run()
        self.assertEqual(dst.puts, 0)


class ContentTests(unittest.TestCase):
    def test_parser_and_function_agree_on_column_order(self):
        with zipfile.ZipFile(ROOT / "content/FOCUS_OCI_GOV.zip") as package:
            xml = package.read("content.xml").decode()
        header = re.search("<HeaderContent>(.*?)</HeaderContent>", xml, re.S)[1].split(",")
        header[0] = header[0].removeprefix("l")
        self.assertEqual(header, list(FOCUS_COLUMNS))
        example = next(csv.reader([re.search("<ExampleContent>(.*?)</ExampleContent>", xml, re.S)[1]]))
        self.assertEqual(len(example), len(FOCUS_COLUMNS))
        parser = xml[xml.index("<Parser "):]
        names = {n: d for n, d in re.findall(r"<Name>(\w+)</Name>\s*<DisplayName>(\w+)</DisplayName>", xml[xml.index("<FieldNameMaps>"):])}
        for seq, field in re.findall(r"<FieldSeq>(\d+)</FieldSeq>\s*<FieldName>(\w+)</FieldName>", parser):
            shown = names.get(field, field).lower()
            column = FOCUS_COLUMNS[int(seq) - 1].lower()
            self.assertIn(shown, {column, "l" + column} | ({"time"} if column == "chargeperiodstart" else set()))

    def test_dashboard_is_whole_and_realm_neutral(self):
        text = (ROOT / "content/dashboard.template.json").read_text(encoding="utf-8")
        for word in ("oc1", "frankfurt", "EUR"):
            self.assertNotIn(word, text)
        # Terraform's templatefile fails on any placeholder it was not given.
        self.assertEqual(set(re.findall(r"[$%]\{(\w*)", text)), {"compartment_ocid", "tenancy_ocid", "region", "realm"})
        board = json.loads(text)["dashboards"][0]
        searches = {s["id"]: s for s in board["savedSearches"]}
        self.assertEqual(sorted(t["savedSearchId"] for t in board["tiles"]), sorted(searches))
        for tile in board["tiles"]:
            if "COST" in tile["displayName"]:
                query = searches[tile["savedSearchId"]]["uiConfig"]["queryString"]
                self.assertIn("sum(oci_AttributedCost)", query)


class MiscTests(unittest.TestCase):
    def test_settings_are_validated(self):
        with self.assertRaisesRegex(ConfigError, "COST_SOURCE"):
            settings("")
        with self.assertRaisesRegex(ConfigError, "LOOKBACK_DAYS"):
            settings("focus", LOOKBACK_DAYS="ten")
        with self.assertRaisesRegex(ConfigError, "DEST_BUCKET"):
            settings("focus", DEST_BUCKET="")

    def test_money(self):
        self.assertEqual(money(""), 0)

    def test_preflight_choice(self):
        self.assertEqual(preflight.recommend({"focus": False, "cost_csv": True, "usage_api": True}), "cost_csv")
        self.assertIsNone(preflight.recommend({}))
        self.assertEqual(preflight.realm_of("ocid1.tenancy.oc3..x"), "oc3")

    def test_candidates_match_their_realm(self):
        self.assertEqual(sorted(preflight.USAGE_REPORT_TENANCY), ["oc2", "oc3"])
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for realm, ocid in preflight.USAGE_REPORT_TENANCY.items():
            self.assertRegex(ocid, rf"^ocid1\.tenancy\.{realm}\.\.[a-z2-7]{{60}}$")
            self.assertIn(ocid, readme)
            example = (ROOT / f"terraform/examples/{realm}.tfvars.example").read_text(encoding="utf-8")
            self.assertIn(f'# usage_report_tenancy_ocid = "{ocid}"', example)  # present, but commented out
        for source in (ROOT / "terraform").glob("*.tf"):  # and never a default
            self.assertNotIn("ocid1.tenancy.oc2..aaaa", source.read_text(encoding="utf-8"))
            self.assertNotIn("ocid1.tenancy.oc3..aaaa", source.read_text(encoding="utf-8"))


class DiagnosisTests(unittest.TestCase):
    OC2 = preflight.USAGE_REPORT_TENANCY["oc2"]

    def cause(self, **changes):
        facts = {"realm": "oc2", "region": "us-luke-1", "home": "us-luke-1", "report_namespace": "bling",
                 "own_namespace": "mine", "errors": [(404, "BucketNotFound")], "endorsements": []}
        facts.update(changes)
        cause, lines = preflight.diagnose(**facts)
        return cause, " ".join(text for _, text in lines)

    def test_each_cause(self):
        for want, changes in {
            "home_region_unknown": {"home": None},
            "service": {"errors": [(404, "BucketNotFound"), (401, "NotAuthenticated")]},
            "namespace": {"report_namespace": "mine"},
            "namespace_unconfirmed": {"errors": [(404, "NamespaceNotFound")]},
            "endorsed_but_unreadable": {"endorsements": [("p", "group a", self.OC2)]},
            "endorsement_mismatch": {"endorsements": [("p", "group a", "ocid1.tenancy.oc1..x")]},
            "no_endorsement": {},
            "undetermined": {"endorsements": None},
        }.items():
            with self.subTest(want):
                self.assertEqual(self.cause(**changes)[0], want)

    def test_all_five_checks_are_reported_in_order(self):
        text = self.cause()[1]
        places = [text.index(k) for k in ("realm:", "home region:", "namespace:", "bucket:", "authorization:")]
        self.assertEqual(places, sorted(places))

    def test_never_offers_a_policy_statement(self):
        output = " ".join([self.cause()[1], preflight.DEFAULT_NEXT_STEP, *preflight.NEXT_STEP.values()])
        for phrase in ("Endorse group", "Define tenancy", "Allow ", "add this", "add a policy"):
            self.assertNotIn(phrase, output)

    def test_reads_existing_endorsements(self):
        def policy(name, *statements, state="ACTIVE"):
            return NS(name=name, statements=list(statements), lifecycle_state=state)

        found = preflight.object_endorsements([
            policy("a", f"DEFINE tenancy Usage-Report as {self.OC2}", "endorse group 'D'/'Fin' to read objects in tenancy usage-report"),
            policy("b", "Endorse any-user to {STREAM_PRODUCE} in tenancy other", "Allow group x to read objects in tenancy"),
            policy("c", "Endorse group y to {OBJECT_INSPECT, OBJECT_READ} in any-tenancy"),
            policy("d", "Endorse group z to read objects in tenancy usage-report", state="INACTIVE"),
            policy("e", "Endorse group w to read objects in tenancy nowhere"),
        ])
        self.assertEqual(found, [("a", "group 'D'/'Fin'", self.OC2), ("c", "group y", "any-tenancy"), ("e", "group w", "undefined")])


class PreflightRunTests(unittest.TestCase):
    """Whole script, with a stand-in for the OCI SDK that has no write calls at all."""

    def run_main(self, region="us-luke-1", realm="oc2", report=None, usage=True, policies=()):
        def denied(*a, **k):
            error = HttpError(404)
            error.code = "BucketNotFound"
            raise error

        client = lambda **calls: (lambda *a, **k: NS(**calls))
        oci = NS(
            config=NS(from_file=lambda *a: {"region": region, "tenancy": f"ocid1.tenancy.{realm}..x"}),
            pagination=NS(list_call_get_all_results=lambda call, *a: call(*a)),
            identity=NS(IdentityClient=client(
                list_region_subscriptions=lambda t: NS(data=[NS(region_name=region, is_home_region=True)]),
                list_policies=lambda t: NS(data=list(policies)))),
            object_storage=NS(ObjectStorageClient=client(list_objects=report or denied, get_namespace=lambda: NS(data="mine"))),
            usage_api=NS(UsageapiClient=client(request_summarized_usages=lambda d, limit: NS(data=NS(items=[1] if usage else []))),
                         models=NS(RequestSummarizedUsagesDetails=lambda **k: None)),
            log_analytics=NS(LogAnalyticsClient=client(get_namespace=lambda n: NS(data=NS(is_onboarded=True)))),
            resource_scheduler=NS(ScheduleClient=client(list_schedules=lambda **k: None)),
        )
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"oci": oci}), mock.patch.object(sys, "argv", ["preflight.py"]), \
                contextlib.redirect_stdout(out):
            return preflight.main(), out.getvalue()

    def test_wrong_realm_stops_everything(self):
        code, text = self.run_main(realm="oc1")
        self.assertEqual(code, 1)
        self.assertNotIn("reports", text)

    def test_denied_reports_make_the_fallback_provisional_in_both_realms(self):
        for region, realm in (("us-langley-1", "oc2"), ("us-gov-ashburn-1", "oc3")):
            code, text = self.run_main(region, realm)
            self.assertEqual(code, 2)
            self.assertIn("Finding: no_endorsement", text)
            self.assertIn("provisional", text)
            self.assertNotIn("Endorse group", text)

    def test_nothing_works(self):
        self.assertEqual(self.run_main(usage=False)[0], 1)

    def test_focus_on_a_single_day_is_found(self):
        prefixes = []

        def one_day(ns, bucket, prefix, limit):
            prefixes.append(prefix)
            return NS(data=NS(objects=[1] if len(prefixes) == 3 else []))

        code, text = self.run_main(report=one_day)
        self.assertEqual(code, 0)
        self.assertIn('cost_source = "focus"', text)


class PrivateNetworkTests(unittest.TestCase):
    def test_no_route_to_the_internet(self):
        text = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "terraform").glob("*.tf"))
        for word in ("oci_core_internet_gateway", "oci_core_nat_gateway", "0.0.0.0/0", "oci_core_drg"):
            self.assertNotIn(word, text)
        self.assertIn("prohibit_public_ip_on_vnic = true", text)


if __name__ == "__main__":
    unittest.main()
