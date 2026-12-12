"""Declarative dataset contracts shared by cleaning, validation, loading and quality checks."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    columns: dict[str, str]  # column -> type: str | int | float | date | datetime | bool
    primary_key: tuple[str, ...]
    required: tuple[str, ...] = ()
    event_date: str | None = None  # column used for freshness
    nullable: tuple[str, ...] = field(default_factory=tuple)

    @property
    def raw_table(self) -> str:
        return f"raw.{self.name}"


SPECS: dict[str, DatasetSpec] = {
    s.name: s
    for s in [
        DatasetSpec(
            "geography",
            {"country_code": "str", "country_name": "str", "region": "str", "standard_delivery_days": "int"},
            ("country_code",),
            required=("country_code", "country_name", "region"),
        ),
        DatasetSpec(
            "sales_channels",
            {"channel_code": "str", "channel_name": "str", "channel_type": "str", "description": "str"},
            ("channel_code",),
            required=("channel_code", "channel_name"),
            nullable=("description",),
        ),
        DatasetSpec(
            "suppliers",
            {"supplier_id": "str", "supplier_name": "str", "supplier_country_code": "str",
             "standard_lead_time_days": "int", "reliability_score": "float"},
            ("supplier_id",),
            required=("supplier_id", "supplier_name"),
        ),
        DatasetSpec(
            "products",
            {"product_id": "str", "sku": "str", "product_name": "str", "category": "str", "brand": "str",
             "supplier_id": "str", "launch_date": "date", "base_return_rate": "float"},
            ("product_id",),
            required=("product_id", "sku", "category", "supplier_id"),
        ),
        DatasetSpec(
            "product_price_history",
            {"product_id": "str", "effective_from": "date", "effective_to": "date", "list_price": "float",
             "unit_cost": "float"},
            ("product_id", "effective_from"),
            required=("product_id", "effective_from", "list_price", "unit_cost"),
            nullable=("effective_to",),
        ),
        DatasetSpec(
            "campaigns",
            {"campaign_id": "str", "campaign_name": "str", "marketing_channel": "str", "target_region": "str",
             "objective": "str", "start_date": "date", "end_date": "date", "planned_budget": "float",
             "campaign_type": "str"},
            ("campaign_id",),
            required=("campaign_id", "marketing_channel", "start_date", "end_date"),
        ),
        DatasetSpec(
            "marketing_spend",
            {"campaign_id": "str", "spend_date": "date", "spend_usd": "float", "impressions": "int", "clicks": "int"},
            ("campaign_id", "spend_date"),
            required=("campaign_id", "spend_date", "spend_usd"),
            event_date="spend_date",
        ),
        DatasetSpec(
            "customers",
            {"customer_id": "str", "signup_date": "date", "country_code": "str", "segment": "str",
             "acquisition_channel": "str", "acquisition_campaign_id": "str", "email_opt_in": "bool"},
            ("customer_id",),
            required=("customer_id", "signup_date", "country_code"),
            event_date="signup_date",
            nullable=("acquisition_campaign_id",),
        ),
        DatasetSpec(
            "orders",
            {"order_id": "str", "customer_id": "str", "order_ts": "datetime", "channel_code": "str", "status": "str",
             "discount_pct": "float", "shipping_fee": "float", "ship_date": "date", "delivered_date": "date",
             "promised_delivery_date": "date"},
            ("order_id",),
            required=("order_id", "customer_id", "order_ts", "channel_code", "status"),
            event_date="order_ts",
            nullable=("ship_date", "delivered_date"),
        ),
        DatasetSpec(
            "order_items",
            {"order_item_id": "str", "order_id": "str", "product_id": "str", "quantity": "int",
             "unit_list_price": "float", "unit_price": "float", "unit_cost": "float"},
            ("order_item_id",),
            required=("order_item_id", "order_id", "product_id", "quantity", "unit_price", "unit_cost"),
        ),
        DatasetSpec(
            "payments",
            {"payment_id": "str", "order_id": "str", "payment_date": "date", "payment_method": "str",
             "amount_usd": "float", "payment_status": "str"},
            ("payment_id",),
            required=("payment_id", "order_id", "payment_date", "amount_usd", "payment_status"),
            event_date="payment_date",
        ),
        DatasetSpec(
            "returns",
            {"return_id": "str", "order_item_id": "str", "order_id": "str", "product_id": "str", "return_date": "date",
             "quantity_returned": "int", "refund_amount_usd": "float", "return_reason": "str", "restocked": "bool"},
            ("return_id",),
            required=("return_id", "order_item_id", "order_id", "return_date", "quantity_returned"),
            event_date="return_date",
        ),
        DatasetSpec(
            "inventory_snapshots",
            {"snapshot_date": "date", "product_id": "str", "opening_units": "int", "units_received": "int",
             "units_demanded": "int", "units_backordered": "int", "closing_units": "int", "reorder_point": "int",
             "units_on_order": "int"},
            ("snapshot_date", "product_id"),
            required=("snapshot_date", "product_id", "closing_units"),
            event_date="snapshot_date",
        ),
        DatasetSpec(
            "public_holidays",
            {"holiday_date": "date", "country_code": "str", "local_name": "str", "holiday_name": "str",
             "is_global": "bool", "holiday_types": "str"},
            ("holiday_date", "country_code", "holiday_name"),
            required=("holiday_date", "country_code", "holiday_name"),
            nullable=("local_name", "holiday_types"),
        ),
    ]
}

# Load order respects logical dependencies (reference data first).
LOAD_ORDER = [
    "geography", "sales_channels", "suppliers", "products", "product_price_history", "campaigns",
    "marketing_spend", "customers", "orders", "order_items", "payments", "returns", "inventory_snapshots",
    "public_holidays",
]
