"""Exercise the same imports and function entry point used by the Console walkthrough."""
import gzip
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest import mock

import test_collector as fixtures
from gov_regions import GOV_REGIONS, REGION_KEYS
from prepare import prepare

ROOT = fixtures.ROOT


def inputs(region):
    realm = GOV_REGIONS[region]
    key = REGION_KEYS[region]
    return dict(region=region, tenancy=f"ocid1.tenancy.{realm}..tenant",
                compartment=f"ocid1.compartment.{realm}..demo", namespace="examplegov",
                log_group=f"ocid1.loganalyticsloggroup.{realm}.{key}.group",
                stream=f"ocid1.stream.{realm}.{key}.events")


class ManualImports(unittest.TestCase):
    def test_all_five_regions(self):
        self.assertEqual(len(GOV_REGIONS), 5)
        for region, realm in GOV_REGIONS.items():
            with self.subTest(region=region):
                args = inputs(region)
                files = prepare(**args)
                rule = files["createFocusObjectRule.json"]
                self.assertEqual(rule["osBucketName"], "Cost_Usage_Reports")
                self.assertEqual(rule["osNamespace"], args["namespace"])
                self.assertEqual(rule["logSourceName"], "FOCUS_OCI")
                self.assertEqual(rule["streamId"], args["stream"])
                self.assertEqual(rule["logGroupId"], args["log_group"])
                self.assertEqual(rule["collectionType"], "LIVE")
                board = files["FinOps_final.json"]["dashboards"][0]
                self.assertEqual(len(board["tiles"]), 11)
                self.assertEqual(board["compartmentId"], args["compartment"])
                self.assertIn(f".{realm}.", board["dashboardId"])
                self.assertIn("$(dashboard.params.", json.dumps(board))
                self.assertIn(region, json.dumps(board))
                self.assertIn(args["tenancy"], json.dumps(board))
                self.assertNotIn("${", json.dumps(files))

    def test_mixed_or_commercial_inputs_fail(self):
        for field in ("tenancy", "compartment", "log_group", "stream"):
            args = inputs("us-langley-1")
            args[field] = inputs("us-gov-chicago-1")[field]
            with self.assertRaises(ValueError):
                prepare(**args)
        for patch in (dict(region="us-ashburn-1"), dict(stream="ocid1.stream.oc2.luf.test"),
                      dict(log_group="ocid1.loggroup.oc2.lfi.test"), dict(namespace="<Namespace>")):
            with self.assertRaises(ValueError):
                prepare(**dict(inputs("us-langley-1"), **patch))

    def test_registry_host_and_build_only_with_stub_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = pathlib.Path(folder) / "engine"
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*"\n')
            fake.chmod(0o700)
            for region in [*GOV_REGIONS, "us-ashburn-1"]:
                proc = subprocess.run([ROOT / "scripts/build_push.sh", region, "ns", "copyusagereport", "v1"],
                                      env=dict(os.environ, CONTAINER_ENGINE=str(fake)), capture_output=True, text=True)
                if region in GOV_REGIONS:
                    self.assertEqual(proc.returncode, 0)
                    self.assertIn(f"push ocir.{region}.oci.oraclegovcloud.com/ns/copyusagereport:v1", proc.stdout)
                else:
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertNotIn("push ", proc.stdout)


    def test_invocation_cli_rejects_mixed_regions_before_call(self):
        with tempfile.TemporaryDirectory() as folder:
            cli = pathlib.Path(folder) / "oci"
            cli.write_text('#!/bin/sh\necho "$*"\n')
            cli.chmod(0o700)
            for region, realm in GOV_REGIONS.items():
                for key in (REGION_KEYS[region], region, "iad"):
                    result = subprocess.run(
                        [ROOT / "scripts/invoke.sh", f"ocid1.fnfunc.{realm}.{key}.demo"],
                        env=dict(os.environ, REGION=region, PATH=folder + os.pathsep + os.environ["PATH"]),
                        capture_output=True, text=True)
                    if key == "iad":
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stdout, "")
                    else:
                        self.assertEqual(result.returncode, 0)
                        self.assertIn(f"fn function invoke --region {region} ", result.stdout)


class FunctionEntry(unittest.TestCase):
    def run_function(self, region, tenant, overrides=None):
        now = datetime.now(timezone.utc)
        day = (now - timedelta(days=3)).strftime("%Y/%m/%d")
        source, destination = fixtures.Store(), fixtures.Store()
        source.add(f"FOCUS Reports/{day}/report.csv", gzip.decompress(fixtures.gz(
            [fixtures.FOCUS_COLUMNS, fixtures.focus_row(SubAccountId=tenant)])))
        src = next(iter(source.objects.values()))
        src.time_created = src.time_modified = now - timedelta(days=2)
        src.name = f"FOCUS Reports/{day}/report.csv"
        def dispatch(method):
            def call(ns, bucket, *args, **kwargs):
                if bucket == tenant:
                    self.assertEqual(ns, "billing")
                    target = source
                else:
                    self.assertEqual((ns, bucket), ("examplegov", "Cost_Usage_Reports"))
                    target = destination
                return getattr(target, method)(ns, bucket, *args, **kwargs)
            return call
        store = NS(**{m: dispatch(m) for m in ("list_objects", "get_object", "head_object", "put_object")})
        def client(config, **kwargs):
            self.assertEqual(config["region"], region)
            return store
        signer = NS(region=region, tenancy_id=tenant)
        sdk = NS(auth=NS(signers=NS(get_resource_principals_signer=lambda: signer)),
                 retry=NS(DEFAULT_RETRY_STRATEGY=None), object_storage=NS(ObjectStorageClient=client))
        fdk = NS(response=NS(Response=lambda ctx, response_data, headers: json.loads(response_data)))
        cfg = dict(COST_SOURCE="focus", DEST_NAMESPACE="examplegov", REPORT_NAMESPACE="billing",
                   DEST_BUCKET="Cost_Usage_Reports", HOME_REGION=region)
        cfg.update(overrides or {})
        ctx = NS(Config=lambda: cfg)
        with mock.patch.dict(sys.modules, {"oci": sdk, "fdk": fdk}):
            spec = importlib.util.spec_from_file_location("func", ROOT / "function/func.py")
            fn = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(fn)
            return fn.handler(ctx), fn.handler(ctx)

    def test_resource_principal_copy_then_retry(self):
        for region in GOV_REGIONS:
            first, second = self.run_function(region, inputs(region)["tenancy"])
            self.assertEqual(first["rows"], 1)
            self.assertTrue(first["written"][0].endswith("/report.csv.gz"))
            self.assertEqual(second["already_present"], 1)
            self.assertFalse(second["written"])

    def test_wrong_principal_or_home_rejected(self):
        tenant = inputs("us-luke-1")["tenancy"]
        for region, cfg in (("us-ashburn-1", {}), ("us-gov-chicago-1", {}),
                            ("us-luke-1", {"HOME_REGION": "us-langley-1"}),
                            ("us-luke-1", {"TENANCY_OCID": "ocid1.tenancy.oc2..other"})):
            with self.assertRaises(ValueError):
                self.run_function(region, tenant, cfg)
