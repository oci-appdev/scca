"""Column contract for the FOCUS_OCI Log Analytics parser, plus the converters.

The parser maps fields BY POSITION, so every object that lands in the bucket has to
carry these 49 columns in exactly this order, whatever the source was.
"""
import calendar
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

FOCUS_COLUMNS = (
    "AvailabilityZone,BilledCost,BillingAccountId,BillingAccountName,BillingCurrency,"
    "BillingPeriodEnd,BillingPeriodStart,ChargeCategory,ChargeDescription,ChargeFrequency,"
    "ChargePeriodEnd,ChargePeriodStart,ChargeSubcategory,CommitmentDiscountCategory,"
    "CommitmentDiscountId,CommitmentDiscountName,CommitmentDiscountType,EffectiveCost,"
    "InvoiceIssuer,ListCost,ListUnitPrice,PricingCategory,PricingQuantity,PricingUnit,"
    "Provider,Publisher,Region,ResourceId,ResourceName,ResourceType,ServiceCategory,"
    "ServiceName,SkuId,SkuPriceId,SubAccountId,SubAccountName,Tags,UsageQuantity,UsageUnit,"
    "oci_ReferenceNumber,oci_CompartmentId,oci_CompartmentName,oci_OverageFlag,"
    "oci_UnitPriceOverage,oci_BilledQuantityOverage,oci_CostOverage,oci_AttributedUsage,"
    "oci_AttributedCost,oci_BackReferenceNumber"
).split(",")

# Oracle's documentation and its files do not always agree on these names.
ALIASES = {
    "invoiceissuername": "InvoiceIssuer",
    "providername": "Provider",
    "publishername": "Publisher",
    "lavailabilityzone": "AvailabilityZone",
}
REQUIRED_FOCUS = ("BilledCost", "ChargePeriodStart", "ChargePeriodEnd", "ServiceName", "SubAccountId")
REQUIRED_COST_CSV = (
    "lineItem/intervalUsageStart", "lineItem/intervalUsageEnd", "lineItem/tenantId",
    "product/service", "cost/myCost", "usage/billedQuantity",
)


class SchemaError(ValueError):
    """The source file does not look like the report type we were told to expect."""


def clean(value):
    """One physical line per record: the parser is single-line."""
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def money(value):
    """Decimal for a numeric cell; blank is zero, garbage is an error, never a silent zero."""
    text = clean(value)
    if not text:
        return Decimal(0)
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise SchemaError(f"not a number: {text[:40]!r}") from None
    if not number.is_finite():
        raise SchemaError(f"not a finite number: {text[:40]!r}")
    return number


def number_text(value):
    """Plain (never scientific) notation for a numeric cell. Blank stays blank."""
    return "" if clean(value) == "" else format(money(value), "f")


def parse_time(text):
    text = clean(text)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise SchemaError(f"not a timestamp: {text[:40]!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def minute(when):
    """The form Oracle's own FOCUS files use, and the parser was built on: 2026-01-31T19:00Z."""
    return when.strftime("%Y-%m-%dT%H:%MZ")


def billing_period(when):
    last = calendar.monthrange(when.year, when.month)[1]
    return (f"{when:%Y-%m}-01T00:00:00.000Z", f"{when:%Y-%m}-{last:02d}T23:59:59.999Z")


def resource_type(ocid):
    parts = clean(ocid).split(".")
    return parts[1] if len(parts) > 2 and parts[0] == "ocid1" else ""


def _row(values):
    unknown = set(values) - set(FOCUS_COLUMNS)
    if unknown:
        raise AssertionError(f"not FOCUS columns: {unknown}")
    return [clean(values.get(name, "")) for name in FOCUS_COLUMNS]


class FocusMapper:
    """FOCUS in, FOCUS out: reorders columns only when the header differs from the contract."""

    def __init__(self, header, tenancy_ocid="", tenancy_name=""):
        by_lower = {name.lower(): name for name in FOCUS_COLUMNS}
        self.position = {}
        self.dropped = []
        for index, raw in enumerate(header):
            key = raw.strip().lstrip("\ufeff").lower()
            name = ALIASES.get(key) or by_lower.get(key)
            if name is None:
                self.dropped.append(raw)
            elif name in self.position:
                raise SchemaError(f"column {name} appears twice")
            else:
                self.position[name] = index
        missing = [name for name in REQUIRED_FOCUS if name not in self.position]
        if missing:
            raise SchemaError(f"not a FOCUS report, missing: {', '.join(missing)}")
        self.width = len(header)
        self.identical = (
            self.width == len(FOCUS_COLUMNS)
            and all(self.position.get(n) == i for i, n in enumerate(FOCUS_COLUMNS))
        )

    def convert(self, row):
        values = {name: row[index] for name, index in self.position.items()}
        # Only when Oracle omits the whole column. A blank cell is left alone.
        if "oci_AttributedCost" not in self.position:
            values["oci_AttributedCost"] = values["BilledCost"]
        return _row(values)

    def cost(self, row):
        return money(row[self.position["BilledCost"]])


class CostCsvMapper:
    """OCI proprietary cost report (reports/cost-csv) to FOCUS columns."""

    identical = False

    def __init__(self, header, tenancy_ocid="", tenancy_name=""):
        self.width = len(header)
        self.dropped = []
        self.position = {}
        self.tags = []
        for index, raw in enumerate(header):
            name = raw.strip().lstrip("\ufeff")
            if name.startswith("tags/"):
                self.tags.append((name[5:], index))
            else:
                self.position[name.lower()] = index
        missing = [n for n in REQUIRED_COST_CSV if n.lower() not in self.position]
        if missing:
            raise SchemaError(f"not an OCI cost report, missing: {', '.join(missing)}")
        self.tenancy_ocid = tenancy_ocid
        self.tenancy_name = tenancy_name

    def _get(self, row, *names):
        for name in names:
            index = self.position.get(name.lower())
            if index is not None:
                return clean(row[index])
        return ""

    def cost(self, row):
        return money(self._get(row, "cost/myCost"))

    def convert(self, row):
        get = lambda *names: self._get(row, *names)
        start = parse_time(get("lineItem/intervalUsageStart"))
        end = parse_time(get("lineItem/intervalUsageEnd"))
        period_start, period_end = billing_period(start)
        cost = number_text(get("cost/myCost"))
        quantity = number_text(get("usage/billedQuantity"))
        tenant = get("lineItem/tenantId")
        tags = {name: row[index] for name, index in self.tags if row[index]}
        return _row({
            "AvailabilityZone": get("product/availabilityDomain"),
            "BilledCost": cost,
            "BillingAccountId": get("cost/subscriptionId"),
            "BillingCurrency": get("cost/currencyCode"),
            "BillingPeriodStart": period_start,
            "BillingPeriodEnd": period_end,
            "ChargeCategory": "Usage",
            "ChargeDescription": get("product/Description"),
            "ChargeFrequency": "Usage-based",
            "ChargePeriodStart": minute(start),
            "ChargePeriodEnd": minute(end),
            "EffectiveCost": cost,
            "InvoiceIssuer": "Oracle",
            "PricingQuantity": quantity,
            "PricingUnit": get("cost/skuUnitDescription"),
            "Provider": "Oracle",
            "Publisher": "Oracle",
            "Region": get("product/region"),
            "ResourceId": get("product/resourceId"),
            "ResourceType": resource_type(get("product/resourceId")),
            "ServiceName": get("product/service"),
            "SkuId": get("cost/productSku"),
            "SubAccountId": tenant,
            "SubAccountName": self.tenancy_name if tenant == self.tenancy_ocid and self.tenancy_name else tenant,
            "Tags": json.dumps(tags, sort_keys=True) if tags else "",
            "UsageQuantity": quantity,
            "UsageUnit": get("cost/skuUnitDescription"),
            "oci_ReferenceNumber": get("lineItem/referenceNo"),
            "oci_CompartmentId": get("product/compartmentId"),
            "oci_CompartmentName": get("product/compartmentName"),
            "oci_OverageFlag": get("cost/overageFlag"),
            "oci_UnitPriceOverage": number_text(get("cost/unitPriceOverage")),
            "oci_BilledQuantityOverage": number_text(get("usage/billedQuantityOverage")),
            "oci_CostOverage": number_text(get("cost/myCostOverage")),
            "oci_AttributedUsage": number_text(get("usage/attributedUsage")) or quantity,
            "oci_AttributedCost": number_text(get("cost/attributedCost")) or cost,
            # Oracle's docs use both spellings.
            "oci_BackReferenceNumber": get("lineItem/backreferenceNo", "lineItem/backReference"),
        })


def usage_summary_row(item, start, end, tenancy_ocid, tenancy_name):
    """One Usage API UsageSummary to a FOCUS row."""
    period_start, period_end = billing_period(start)
    cost = number_text(repr(item.computed_amount) if isinstance(item.computed_amount, float) else item.computed_amount) or "0"
    quantity = number_text(repr(item.computed_quantity) if isinstance(item.computed_quantity, float) else item.computed_quantity) or "0"
    tenant = item.tenant_id or tenancy_ocid
    name = item.tenant_name or (tenancy_name if tenant == tenancy_ocid else "") or tenant
    overage = clean(item.overages_flag)
    return _row({
        "AvailabilityZone": item.ad,
        "BilledCost": cost,
        "BillingAccountId": item.subscription_id,
        "BillingCurrency": item.currency,
        "BillingPeriodStart": period_start,
        "BillingPeriodEnd": period_end,
        "ChargeCategory": "Usage",
        "ChargeDescription": item.sku_name,
        "ChargeFrequency": "Usage-based",
        "ChargePeriodStart": minute(start),
        "ChargePeriodEnd": minute(end),
        "EffectiveCost": cost,
        "InvoiceIssuer": "Oracle",
        "PricingQuantity": quantity,
        "PricingUnit": item.unit,
        "Provider": "Oracle",
        "Publisher": "Oracle",
        "Region": item.region,
        "ResourceId": item.resource_id,
        "ResourceType": resource_type(item.resource_id),
        "ServiceName": item.service,
        "SkuId": item.sku_part_number,
        "SubAccountId": tenant,
        "SubAccountName": name,
        "UsageQuantity": quantity,
        "UsageUnit": item.unit,
        "oci_CompartmentId": item.compartment_id,
        "oci_CompartmentName": item.compartment_name,
        "oci_OverageFlag": overage,
        # The API reports a flag, not a split, so a flagged row counts in full.
        "oci_CostOverage": cost if overage.upper() == "Y" else "",
        "oci_AttributedUsage": number_text(item.attributed_usage) or quantity,
        "oci_AttributedCost": number_text(item.attributed_cost) or cost,
    })
