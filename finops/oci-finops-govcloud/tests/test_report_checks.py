"""Offline regression checks for the CSV validation command and both Usage API callers."""
import contextlib
import gzip
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import test_collector as fixtures
import check_cost_csv
import preflight
from collector import ConfigError, usage_options


class UsageGrouping(unittest.TestCase):
    def test_probe_and_function_build_the_same_supported_request(self):
        with mock.patch.object(preflight, "usage_options", wraps=usage_options) as probe:
            status, _ = fixtures.PreflightRunTests().run_main()
        self.assertEqual(status, 2)  # fake report bucket is denied, Usage API works
        probe.assert_called_once()
        options = usage_options(*probe.call_args.args)
        self.assertEqual(options, {"group_by": ["service", "compartmentName", "unit"], "compartment_depth": 6})

        model = mock.Mock(return_value=object())
        sdk = NS(usage_api=NS(models=NS(RequestSummarizedUsagesDetails=model)))
        with mock.patch.dict(sys.modules, {"oci": sdk, "fdk": NS(response=None)}):
            spec = importlib.util.spec_from_file_location("func", fixtures.ROOT / "function/func.py")
            function = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(function)
            client = mock.Mock()
            client.request_summarized_usages.return_value = NS(data=NS(items=[]), next_page=None)
            query = function.usage_query(client, fixtures.settings("usage_api"))
            list(query(fixtures.NOW, fixtures.NOW + fixtures.timedelta(days=1)))
        self.assertEqual(model.call_args.kwargs["query_type"], "COST")
        for key, value in options.items():
            self.assertEqual(model.call_args.kwargs[key], value)

    def test_custom_keys_and_depth(self):
        keys = ["service", "region", "unit", "skuName"]
        cfg = fixtures.settings("usage_api", USAGE_GROUP_BY=",".join(keys))
        self.assertEqual(usage_options(cfg.usage_group_by), {"group_by": keys})
        self.assertEqual(usage_options(["compartmentId"])["compartment_depth"], 6)

    def test_invalid_override_only_blocks_usage_api(self):
        for keys in ("a,b,c,d,e", "service,service", ", "):
            with self.assertRaises(ConfigError):
                fixtures.settings("usage_api", USAGE_GROUP_BY=keys)
            fixtures.settings("cost_csv", USAGE_GROUP_BY=keys)


class CsvCheck(unittest.TestCase):
    def setUp(self):
        self.source = fixtures.Store(page_size=1)
        self.prefix = "reports/cost-csv/"
        self.input = fixtures.gz([fixtures.COST_HEADER, fixtures.cost_row(cost="901.26")])
        self.reads = []

        def get(ns, tenant, name, if_match):
            self.assertEqual((ns, tenant, if_match), ("bling", fixtures.TENANT, "e1"))
            self.reads.append(name)
            return self.source.get_object(ns, tenant, name)

        self.store = NS(list_objects=self.source.list_objects, get_object=get)

    def check(self, show_total=False):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = check_cost_csv.inspect_report(self.store, fixtures.TENANT, "bling",
                                                   now=fixtures.NOW, show_total=show_total)
        return result, output.getvalue()

    def test_only_newest_eligible_file_read(self):
        for name, hours in (("old", 169), ("older", 48), ("eligible", 24), ("new", 23), ("changed", 36)):
            self.source.add(self.prefix + name + ".csv.gz", self.input, hours)
        self.source.objects[self.prefix + "changed.csv.gz"].time_modified = fixtures.NOW
        status, text = self.check()
        self.assertEqual(self.reads, [self.prefix + "eligible.csv.gz"])
        self.assertEqual(status, 0)
        self.assertIn("eligible: 2", text)
        self.assertIn("PASS: rows converted locally = 1", text)
        self.assertNotIn("901.26", text)
        self.assertNotIn(self.prefix, text)

    def test_no_eligible_reports_no_download(self):
        self.source.add(self.prefix + "old.csv.gz", self.input, 169)
        self.source.add(self.prefix + "ignore.txt", b"", 48)
        self.assertEqual(self.check()[0], 2)
        self.source.add(self.prefix + "new.csv.gz", self.input, 1)
        self.assertIn("WAIT", self.check()[1])
        self.assertEqual(self.reads, [])

    def test_no_download_when_version_is_unknown(self):
        self.source.add(self.prefix + "unknown.csv.gz", self.input, 48, etag=None)
        self.assertEqual(self.check()[0], 1)
        self.assertEqual(self.reads, [])

    def test_plain_csv_explicit_total_and_empty_report(self):
        self.source.add(self.prefix + "test.csv", gzip.decompress(self.input), 168)
        self.assertIn("901.26", self.check(show_total=True)[1])
        self.source.add(self.prefix + "empty.csv.gz", fixtures.gz([fixtures.COST_HEADER]), 25)
        self.assertEqual(self.check()[0], 1)

    def test_schema_failure_redacts_value_and_removes_temporary_files(self):
        self.source.add(self.prefix + "sensitive.csv.gz", fixtures.gz([
            fixtures.COST_HEADER, fixtures.cost_row(cost="private-value")]))
        identity = NS(list_region_subscriptions=lambda t: NS(data=[NS(is_home_region=True, region_name="us-langley-1")]))
        sdk = NS(identity=NS(IdentityClient=lambda *a: identity),
                 object_storage=NS(ObjectStorageClient=lambda *a: self.store))
        cfg = {"region": "us-langley-1", "tenancy": fixtures.TENANT}
        output = io.StringIO()
        inspect = check_cost_csv.inspect_report
        with tempfile.TemporaryDirectory() as parent, mock.patch.object(tempfile, "tempdir", parent), \
                mock.patch.dict(sys.modules, {"oci": sdk}), mock.patch.object(sys, "argv", ["check_cost_csv.py"]), \
                mock.patch.object(check_cost_csv, "connect", return_value=(cfg, {})), \
                mock.patch.object(check_cost_csv, "inspect_report", side_effect=lambda *a, **kw: inspect(*a, now=fixtures.NOW, **kw)), \
                contextlib.redirect_stdout(output):
            self.assertEqual(check_cost_csv.main(), 1)
            self.assertEqual(list(Path(parent).iterdir()), [])
        self.assertIn("SchemaError", output.getvalue())
        self.assertNotIn("private-value", output.getvalue())
        self.assertNotIn("sensitive.csv.gz", output.getvalue())
