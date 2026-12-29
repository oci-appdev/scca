"""Collects OCI cost data into a bucket that Log Analytics watches. No OCI imports: clients are injected.

Log Analytics appends every object it is told about and cannot update a record, so writing the
same cost data twice doubles the numbers. The rules that prevent that:
  * one deterministic object name per source file (or per usage day);
  * writes use If-None-Match: *, so an object is never replaced;
  * a bucket is fed by one source; a second source over the same days is refused.
"""
import csv
import gzip
import hashlib
import logging
import os
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from focus_schema import (FOCUS_COLUMNS, CostCsvMapper, FocusMapper, SchemaError, money,
                          usage_summary_row)

log = logging.getLogger("finops")
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))

SOURCES = ("focus", "cost_csv", "usage_api")
ROOT = "finops/"
# COST includes currency automatically. Keep unit for quantities and the
# compartment name for the dashboard filters. OCI allows four grouping keys.
DEFAULT_GROUP_BY = "service,compartmentName,unit"


class ConfigError(ValueError):
    pass


def usage_options(groups):
    """Request settings shared by the read-only probe and daily COST queries."""
    if not groups or len(groups) > 4 or len(set(groups)) != len(groups):
        raise ConfigError("USAGE_GROUP_BY requires 1 to 4 distinct keys")
    options = {"group_by": list(groups)}
    if any(key in ("compartmentId", "compartmentName", "compartmentPath") for key in groups):
        options["compartment_depth"] = 6
    return options


class NoSourceData(RuntimeError):
    pass


@dataclass
class Settings:
    cost_source: str
    tenancy_ocid: str
    dest_namespace: str
    dest_bucket: str
    tenancy_name: str = ""
    report_namespace: str = "bling"
    lookback_days: int = 7
    settle_days: int = 3
    min_age_hours: int = 24
    time_budget_seconds: int = 240
    usage_group_by: tuple = tuple(DEFAULT_GROUP_BY.split(","))
    allow_source_switch: bool = False

    @classmethod
    def from_config(cls, cfg, tenancy_ocid=""):
        def integer(key, default, low, high):
            raw = str(cfg.get(key, "") or default)
            try:
                value = int(raw)
            except ValueError:
                raise ConfigError(f"{key} must be a whole number, got {raw!r}") from None
            if not low <= value <= high:
                raise ConfigError(f"{key} must be between {low} and {high}, got {value}")
            return value

        def text(key, default=""):
            return str(cfg.get(key, "") or default).strip()

        settings = cls(
            cost_source=text("COST_SOURCE"),
            tenancy_ocid=text("TENANCY_OCID", tenancy_ocid),
            dest_namespace=text("DEST_NAMESPACE"),
            dest_bucket=text("DEST_BUCKET"),
            tenancy_name=text("TENANCY_NAME"),
            report_namespace=text("REPORT_NAMESPACE", "bling"),
            lookback_days=integer("LOOKBACK_DAYS", 7, 1, 365),
            settle_days=integer("SETTLE_DAYS", 3, 1, 31),
            min_age_hours=integer("MIN_AGE_HOURS", 24, 0, 168),
            time_budget_seconds=integer("TIME_BUDGET_SECONDS", 240, 10, 3500),
            usage_group_by=tuple(p.strip() for p in text("USAGE_GROUP_BY", DEFAULT_GROUP_BY).split(",") if p.strip()),
            allow_source_switch=text("ALLOW_SOURCE_SWITCH").lower() == "true",
        )
        if settings.cost_source not in SOURCES:
            raise ConfigError(f"COST_SOURCE must be one of {', '.join(SOURCES)}; run scripts/preflight.py to pick one")
        for key in ("tenancy_ocid", "dest_namespace", "dest_bucket"):
            if not getattr(settings, key):
                raise ConfigError(f"{key.upper()} is not set")
        if settings.cost_source == "usage_api":
            usage_options(settings.usage_group_by)
            if settings.lookback_days < settings.settle_days:
                raise ConfigError("LOOKBACK_DAYS must be at least SETTLE_DAYS for usage_api")
        return settings


@dataclass
class Result:
    source: str
    written: list = field(default_factory=list)
    already_present: int = 0
    too_new: int = 0
    empty_days: list = field(default_factory=list)
    changed_after_copy: list = field(default_factory=list)
    remaining: int = 0
    rows: int = 0
    billed_cost: Decimal = Decimal(0)

    def as_dict(self):
        out = dict(self.__dict__)
        out["billed_cost"] = format(self.billed_cost, "f")
        return out


class Collector:
    def __init__(self, settings, source_store, dest_store, usage_query=None, now=None, clock=time.monotonic):
        """source_store/dest_store: ObjectStorageClient. usage_query(start, end) yields UsageSummary."""
        self.s = settings
        self.src = source_store
        self.dst = dest_store
        self.usage_query = usage_query
        self.now = now or datetime.now(timezone.utc)
        self.clock = clock
        self.started = clock()

    # ---- listing -------------------------------------------------------------------------
    @staticmethod
    def _list(client, namespace, bucket, prefix):
        start = None
        while True:
            kwargs = {"prefix": prefix, "fields": "name,size,etag,timeCreated,timeModified"}
            if start:
                kwargs["start"] = start
            page = client.list_objects(namespace, bucket, **kwargs).data
            yield from page.objects or []
            start = page.next_start_with
            if not start:
                return

    def _existing(self):
        names = {o.name for o in self._list(self.dst, self.s.dest_namespace, self.s.dest_bucket, ROOT)}
        mine = f"{ROOT}{self.s.cost_source}/"
        others = sorted({n[len(ROOT):].split("/")[0] for n in names if not n.startswith(mine)})
        if others and not self.s.allow_source_switch:
            raise ConfigError(
                f"bucket already holds data from {', '.join(others)}; loading {self.s.cost_source} too would "
                "double-count overlapping days. Use a new bucket and log group, or purge the overlap in Log "
                "Analytics and set ALLOW_SOURCE_SWITCH=true.")
        return names

    def _out_of_time(self):
        return self.clock() - self.started > self.s.time_budget_seconds

    # ---- entry point ---------------------------------------------------------------------
    def run(self):
        existing = self._existing()
        result = Result(self.s.cost_source)
        if self.s.cost_source == "usage_api":
            self._run_usage_api(existing, result)
        else:
            self._run_reports(existing, result)
        return result

    # ---- report files --------------------------------------------------------------------
    def _candidates(self):
        """(source object, destination name), oldest first."""
        s = self.s
        base = f"{ROOT}{s.cost_source}/"
        today = self.now.date()
        if s.cost_source == "focus":
            for back in range(s.lookback_days, -1, -1):
                folder = (today - timedelta(days=back)).strftime("%Y/%m/%d")
                prefix = f"FOCUS Reports/{folder}/"
                for obj in self._list(self.src, s.report_namespace, s.tenancy_ocid, prefix):
                    yield obj, f"{base}{folder}/{obj.name[len(prefix):]}"
            return
        prefix = "reports/cost-csv/"
        oldest = self.now - timedelta(days=s.lookback_days)
        recent = [o for o in self._list(self.src, s.report_namespace, s.tenancy_ocid, prefix) if o.time_created >= oldest]
        for obj in sorted(recent, key=lambda o: (o.time_created, o.name)):
            yield obj, f"{base}{obj.name[len(prefix):]}"

    def _run_reports(self, existing, result):
        candidates = [(o, n if n.endswith(".gz") else n + ".gz")
                      for o, n in self._candidates() if o.name.endswith((".csv", ".csv.gz"))]
        if not candidates:
            raise NoSourceData(
                f"no {self.s.cost_source} reports in the last {self.s.lookback_days} days under namespace "
                f"{self.s.report_namespace}. Oracle documents FOCUS reports for commercial realms only; "
                "run scripts/preflight.py and choose another COST_SOURCE.")
        newest_allowed = self.now - timedelta(hours=self.s.min_age_hours)
        for index, (obj, name) in enumerate(candidates):
            if name in existing:
                result.already_present += 1
                self._check_unchanged(obj, name, result)
                continue
            if (obj.time_modified or obj.time_created) > newest_allowed:
                result.too_new += 1
                continue
            if self._out_of_time():
                result.remaining = sum(1 for _, n in candidates[index:] if n not in existing)
                log.warning("time budget reached; %d file(s) left for the next run", result.remaining)
                return
            self._copy_report(obj, name, result)

    def _check_unchanged(self, obj, name, result):
        headers = self.dst.head_object(self.s.dest_namespace, self.s.dest_bucket, name).headers
        copied = headers.get("opc-meta-source-etag")
        if copied and copied != obj.etag:
            result.changed_after_copy.append(obj.name)
            log.warning("source changed after it was loaded, records are stale: %s", obj.name)

    def _copy_report(self, obj, name, result):
        mapper_type = FocusMapper if self.s.cost_source == "focus" else CostCsvMapper
        with tempfile.TemporaryDirectory() as work:
            raw = os.path.join(work, "in")
            out = os.path.join(work, "out.csv.gz")
            reply = self.src.get_object(self.s.report_namespace, self.s.tenancy_ocid, obj.name)
            with open(raw, "wb") as handle:
                for chunk in reply.data.raw.stream(1024 * 1024, decode_content=False):
                    handle.write(chunk)
            try:
                rows, cost, identical = self._convert(raw, out, mapper_type)
            except (SchemaError, csv.Error, EOFError, OSError, UnicodeDecodeError) as exc:
                raise SchemaError(f"{obj.name}: {exc}") from exc
            # Unmodified Oracle bytes whenever the layout already matches.
            path = raw if identical and self._is_gzip(raw) else out
            self._put(name, path, {"source-etag": obj.etag or "", "source": self.s.cost_source}, result, rows, cost)

    @staticmethod
    def _is_gzip(path):
        with open(path, "rb") as handle:
            return handle.read(2) == b"\x1f\x8b"

    def _convert(self, raw, out, mapper_type):
        opener = gzip.open if self._is_gzip(raw) else open
        rows, total = 0, Decimal(0)
        with opener(raw, "rt", encoding="utf-8-sig", newline="") as source, \
                gzip.open(out, "wt", encoding="utf-8", newline="", compresslevel=6) as target:
            reader = csv.reader(source)
            header = next(reader, None)
            if not header:
                raise SchemaError("file is empty")
            mapper = mapper_type(header, self.s.tenancy_ocid, self.s.tenancy_name)
            if mapper.dropped:
                log.warning("columns not in the parser, dropped: %s", ", ".join(mapper.dropped))
            writer = csv.writer(target, lineterminator="\n")
            writer.writerow(FOCUS_COLUMNS)
            identical = mapper.identical
            for row in reader:
                if not row:
                    continue
                if len(row) != mapper.width:
                    raise SchemaError(f"line {reader.line_num}: {len(row)} fields, expected {mapper.width}")
                total += mapper.cost(row)
                rows += 1
                if identical and any("\n" in cell or "\r" in cell for cell in row):
                    identical = False  # a multi-line record would split in the parser
                writer.writerow(mapper.convert(row))
        return rows, total, identical

    # ---- Usage API -----------------------------------------------------------------------
    def _run_usage_api(self, existing, result):
        today = self.now.date()
        days = [today - timedelta(days=b) for b in range(self.s.lookback_days, self.s.settle_days - 1, -1)]
        for index, day in enumerate(days):
            name = f"{ROOT}usage_api/{day:%Y/%m/%d}/usage-api.csv.gz"
            if name in existing:
                result.already_present += 1
                continue
            if self._out_of_time():
                result.remaining = len(days) - index
                log.warning("time budget reached; %d day(s) left for the next run", result.remaining)
                return
            start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
            end = start + timedelta(days=1)
            rows, total = 0, Decimal(0)
            with tempfile.TemporaryDirectory() as work:
                path = os.path.join(work, "out.csv.gz")
                with gzip.open(path, "wt", encoding="utf-8", newline="") as target:
                    writer = csv.writer(target, lineterminator="\n")
                    writer.writerow(FOCUS_COLUMNS)
                    for item in self.usage_query(start, end):
                        row = usage_summary_row(item, start, end, self.s.tenancy_ocid, self.s.tenancy_name)
                        total += money(row[FOCUS_COLUMNS.index("BilledCost")])
                        rows += 1
                        writer.writerow(row)
                if rows:
                    self._put(name, path, {"source": "usage_api"}, result, rows, total)
                else:
                    result.empty_days.append(day.isoformat())
        if result.empty_days and not result.written and not result.already_present:
            raise NoSourceData("the Usage API returned no rows for any day in the window; check the "
                               "'read usage-report in tenancy' policy and that this is a metered tenancy")

    # ---- write ---------------------------------------------------------------------------
    def _put(self, name, path, meta, result, rows, cost):
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            handle.seek(0)
            meta = dict(meta, sha256=digest.hexdigest(), rows=str(rows))
            try:
                self.dst.put_object(self.s.dest_namespace, self.s.dest_bucket, name, handle,
                                    if_none_match="*", content_type="application/gzip", opc_meta=meta)
            except Exception as exc:
                if getattr(exc, "status", None) == 412:  # a parallel run won the race
                    result.already_present += 1
                    return
                raise
        result.written.append(name)
        result.rows += rows
        result.billed_cost += cost
        log.info("wrote %s rows=%d billed_cost=%s", name, rows, format(cost, "f"))
