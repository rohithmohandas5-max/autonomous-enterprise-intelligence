"""SQLAlchemy table definitions for the schemas managed by Alembic.

* ``raw``  - validated, typed source data loaded by the ingestion pipeline (full refresh).
* ``ops``  - pipeline metadata: runs, dataset loads, quarantine, data-quality results, logs.
* ``ml``   - model registry and model outputs (forecasts, churn scores, anomalies).

The ``staging``, ``intermediate`` and ``analytics`` schemas are owned by dbt.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


Money = Numeric(14, 2)


class RawMixin:
    ingestion_run_id: Mapped[UUID] = mapped_column("_ingestion_run_id", PGUUID(as_uuid=True), nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(
        "_loaded_at", DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# ----------------------------------------------------------------------------- raw
class RawGeography(RawMixin, Base):
    __tablename__ = "geography"
    __table_args__ = {"schema": "raw"}
    country_code: Mapped[str] = mapped_column(String(2), primary_key=True)
    country_name: Mapped[str] = mapped_column(String(80))
    region: Mapped[str] = mapped_column(String(40))
    standard_delivery_days: Mapped[int] = mapped_column(Integer)


class RawSalesChannel(RawMixin, Base):
    __tablename__ = "sales_channels"
    __table_args__ = {"schema": "raw"}
    channel_code: Mapped[str] = mapped_column(String(8), primary_key=True)
    channel_name: Mapped[str] = mapped_column(String(60))
    channel_type: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)


class RawSupplier(RawMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = {"schema": "raw"}
    supplier_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    supplier_name: Mapped[str] = mapped_column(String(120))
    supplier_country_code: Mapped[str] = mapped_column(String(2))
    standard_lead_time_days: Mapped[int] = mapped_column(Integer)
    reliability_score: Mapped[Decimal] = mapped_column(Numeric(5, 3))


class RawProduct(RawMixin, Base):
    __tablename__ = "products"
    __table_args__ = {"schema": "raw"}
    product_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    sku: Mapped[str] = mapped_column(String(30), unique=True)
    product_name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(60))
    brand: Mapped[str] = mapped_column(String(60))
    supplier_id: Mapped[str] = mapped_column(String(10))
    launch_date: Mapped[date] = mapped_column(Date)
    base_return_rate: Mapped[Decimal] = mapped_column(Numeric(6, 4))


class RawProductPriceHistory(RawMixin, Base):
    __tablename__ = "product_price_history"
    __table_args__ = (
        CheckConstraint("list_price > 0", name="positive_price"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="valid_range"),
        {"schema": "raw"},
    )
    product_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, primary_key=True)
    effective_to: Mapped[date | None] = mapped_column(Date)
    list_price: Mapped[Decimal] = mapped_column(Money)
    unit_cost: Mapped[Decimal] = mapped_column(Money)


class RawCampaign(RawMixin, Base):
    __tablename__ = "campaigns"
    __table_args__ = {"schema": "raw"}
    campaign_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    campaign_name: Mapped[str] = mapped_column(String(160))
    marketing_channel: Mapped[str] = mapped_column(String(40))
    target_region: Mapped[str] = mapped_column(String(40))
    objective: Mapped[str] = mapped_column(String(40))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    planned_budget: Mapped[Decimal] = mapped_column(Money)
    campaign_type: Mapped[str] = mapped_column(String(40))


class RawMarketingSpend(RawMixin, Base):
    __tablename__ = "marketing_spend"
    __table_args__ = (CheckConstraint("spend_usd >= 0", name="non_negative_spend"), {"schema": "raw"})
    campaign_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    spend_date: Mapped[date] = mapped_column(Date, primary_key=True)
    spend_usd: Mapped[Decimal] = mapped_column(Money)
    impressions: Mapped[int] = mapped_column(BigInteger)
    clicks: Mapped[int] = mapped_column(BigInteger)


class RawCustomer(RawMixin, Base):
    __tablename__ = "customers"
    __table_args__ = {"schema": "raw"}
    customer_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    signup_date: Mapped[date] = mapped_column(Date)
    country_code: Mapped[str] = mapped_column(String(2))
    segment: Mapped[str] = mapped_column(String(30))
    acquisition_channel: Mapped[str] = mapped_column(String(40))
    acquisition_campaign_id: Mapped[str | None] = mapped_column(String(10))
    email_opt_in: Mapped[bool] = mapped_column(Boolean)


class RawOrder(RawMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("discount_pct BETWEEN 0 AND 100", name="discount_range"),
        CheckConstraint("status IN ('completed','shipped','processing','cancelled')", name="status_values"),
        Index("ix_raw_orders_customer_id", "customer_id"),
        Index("ix_raw_orders_order_ts", "order_ts"),
        {"schema": "raw"},
    )
    order_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(10))
    order_ts: Mapped[datetime] = mapped_column(DateTime)
    channel_code: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(20))
    discount_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    shipping_fee: Mapped[Decimal] = mapped_column(Money)
    ship_date: Mapped[date | None] = mapped_column(Date)
    delivered_date: Mapped[date | None] = mapped_column(Date)
    promised_delivery_date: Mapped[date] = mapped_column(Date)


class RawOrderItem(RawMixin, Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_quantity"),
        CheckConstraint("unit_price >= 0", name="non_negative_price"),
        Index("ix_raw_order_items_order_id", "order_id"),
        {"schema": "raw"},
    )
    order_item_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(12))
    product_id: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_list_price: Mapped[Decimal] = mapped_column(Money)
    unit_price: Mapped[Decimal] = mapped_column(Money)
    unit_cost: Mapped[Decimal] = mapped_column(Money)


class RawPayment(RawMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (Index("ix_raw_payments_order_id", "order_id"), {"schema": "raw"})
    payment_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(12))
    payment_date: Mapped[date] = mapped_column(Date)
    payment_method: Mapped[str] = mapped_column(String(30))
    amount_usd: Mapped[Decimal] = mapped_column(Money)
    payment_status: Mapped[str] = mapped_column(String(20))


class RawReturn(RawMixin, Base):
    __tablename__ = "returns"
    __table_args__ = (CheckConstraint("quantity_returned > 0", name="positive_quantity"), {"schema": "raw"})
    return_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    order_item_id: Mapped[str] = mapped_column(String(12))
    order_id: Mapped[str] = mapped_column(String(12))
    product_id: Mapped[str] = mapped_column(String(10))
    return_date: Mapped[date] = mapped_column(Date)
    quantity_returned: Mapped[int] = mapped_column(Integer)
    refund_amount_usd: Mapped[Decimal] = mapped_column(Money)
    return_reason: Mapped[str] = mapped_column(String(40))
    restocked: Mapped[bool] = mapped_column(Boolean)


class RawInventorySnapshot(RawMixin, Base):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (CheckConstraint("closing_units >= 0", name="non_negative_stock"), {"schema": "raw"})
    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    product_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    opening_units: Mapped[int] = mapped_column(Integer)
    units_received: Mapped[int] = mapped_column(Integer)
    units_demanded: Mapped[int] = mapped_column(Integer)
    units_backordered: Mapped[int] = mapped_column(Integer)
    closing_units: Mapped[int] = mapped_column(Integer)
    reorder_point: Mapped[int] = mapped_column(Integer)
    units_on_order: Mapped[int] = mapped_column(Integer)


class RawPublicHoliday(RawMixin, Base):
    __tablename__ = "public_holidays"
    __table_args__ = {"schema": "raw"}
    holiday_date: Mapped[date] = mapped_column(Date, primary_key=True)
    country_code: Mapped[str] = mapped_column(String(2), primary_key=True)
    holiday_name: Mapped[str] = mapped_column(String(160), primary_key=True)
    local_name: Mapped[str | None] = mapped_column(String(160))
    is_global: Mapped[bool] = mapped_column(Boolean)
    holiday_types: Mapped[str | None] = mapped_column(String(120))


# ----------------------------------------------------------------------------- ops
class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    __table_args__ = {"schema": "ops"}
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    flow_name: Mapped[str] = mapped_column(String(60))
    trigger: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20))  # running | success | failed | partial
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    steps: Mapped[list | None] = mapped_column(JSONB)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


class DatasetLoad(Base):
    __tablename__ = "dataset_loads"
    __table_args__ = (Index("ix_ops_dataset_loads_dataset", "dataset", "loaded_at"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("ops.pipeline_runs.run_id", ondelete="CASCADE"))
    dataset: Mapped[str] = mapped_column(String(60))
    source_type: Mapped[str] = mapped_column(String(20))
    source_uri: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str | None] = mapped_column(String(64))
    source_modified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows_read: Mapped[int] = mapped_column(Integer)
    duplicates_removed: Mapped[int] = mapped_column(Integer, default=0)
    rows_quarantined: Mapped[int] = mapped_column(Integer, default=0)
    rows_loaded: Mapped[int] = mapped_column(Integer)
    values_standardised: Mapped[int] = mapped_column(Integer, default=0)
    missing_values_filled: Mapped[int] = mapped_column(Integer, default=0)
    null_counts: Mapped[dict | None] = mapped_column(JSONB)
    columns: Mapped[list | None] = mapped_column(JSONB)
    schema_hash: Mapped[str | None] = mapped_column(String(64))
    schema_changed: Mapped[bool] = mapped_column(Boolean, default=False)
    max_event_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[list | None] = mapped_column(JSONB)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QuarantineRecord(Base):
    __tablename__ = "quarantine_records"
    __table_args__ = (Index("ix_ops_quarantine_run", "run_id", "dataset"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("ops.pipeline_runs.run_id", ondelete="CASCADE"))
    dataset: Mapped[str] = mapped_column(String(60))
    rule: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(Text)
    record: Mapped[dict] = mapped_column(JSONB)
    quarantined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DataQualityResult(Base):
    __tablename__ = "data_quality_results"
    __table_args__ = (Index("ix_ops_dq_run", "run_id"), Index("ix_ops_dq_checked", "checked_at"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("ops.pipeline_runs.run_id", ondelete="CASCADE"))
    check_id: Mapped[str] = mapped_column(String(100))
    check_name: Mapped[str] = mapped_column(String(200))
    dimension: Mapped[str] = mapped_column(String(30))  # completeness | validity | uniqueness | consistency | ...
    dataset: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10))  # pass | warn | fail
    severity: Mapped[str] = mapped_column(String(10))  # low | medium | high
    observed_value: Mapped[float | None] = mapped_column(Float)
    threshold: Mapped[str | None] = mapped_column(String(60))
    failing_rows: Mapped[int | None] = mapped_column(BigInteger)
    details: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(20), default="pipeline")  # pipeline | dbt
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KpiSnapshot(Base):
    __tablename__ = "kpi_snapshots"
    __table_args__ = (Index("ix_ops_kpi_snapshot", "kpi_id", "captured_at"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    kpi_id: Mapped[str] = mapped_column(String(60))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    value: Mapped[float | None] = mapped_column(Float)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiQueryLog(Base):
    __tablename__ = "ai_query_log"
    __table_args__ = {"schema": "ops"}
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    mode: Mapped[str] = mapped_column(String(20))  # analyst | sql
    question: Mapped[str | None] = mapped_column(Text)
    generated_sql: Mapped[str | None] = mapped_column(Text)
    executed_sql: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30))
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    row_count: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str | None] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AiUsage(Base):
    """One row per AI analyst request outcome: provider calls (with token usage reported by the
    provider) and requests served without a provider call (cache hits, refusals by AEIP's own limits)."""

    __tablename__ = "ai_usage"
    __table_args__ = (Index("ix_ops_ai_usage_created", "created_at"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str | None] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(String(30))  # plan | repair | explain | cache_hit | blocked
    provider_call: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(30))  # in_flight | success | rate_limited | unavailable | error | ...
    http_status: Mapped[int | None] = mapped_column(Integer)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    thought_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    tokens_estimated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    retry_after_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class AiResponseCache(Base):
    __tablename__ = "ai_response_cache"
    __table_args__ = {"schema": "ops"}
    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    question: Mapped[str] = mapped_column(Text)
    data_version: Mapped[str] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    response: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hits: Mapped[int] = mapped_column(Integer, server_default=text("0"))


class AppUser(Base):
    """An AEIP account. There is no default account: the first administrator is created with
    ``scripts/manage_users.py``; later accounts by an administrator (one-time invitation link)."""

    __tablename__ = "app_users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'analyst', 'viewer')", name="role"),
        CheckConstraint("email = lower(email)", name="email_lower"),
        {"schema": "ops"},
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str | None] = mapped_column(Text)  # Argon2id; NULL until the invitation is used
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[int | None] = mapped_column(BigInteger)


class AuthSession(Base):
    """Server-side session. Only SHA-256 hashes of the session and CSRF tokens are stored."""

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_ops_auth_sessions_user", "user_id"), {"schema": "ops"})
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ops.app_users.id", ondelete="CASCADE"))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))


class AccountToken(Base):
    """One-time invitation or password-reset token (hash only), issued by an administrator."""

    __tablename__ = "account_tokens"
    __table_args__ = (CheckConstraint("purpose IN ('invite', 'reset')", name="purpose"), {"schema": "ops"})
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("ops.app_users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(BigInteger)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_ops_audit_events_created", "created_at"), {"schema": "ops"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_user_id: Mapped[int | None] = mapped_column(BigInteger)
    actor_email: Mapped[str | None] = mapped_column(String(254))
    action: Mapped[str] = mapped_column(String(60))
    outcome: Mapped[str] = mapped_column(String(20))
    target: Mapped[str | None] = mapped_column(String(254))
    ip: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSONB)


class ReportRun(Base):
    __tablename__ = "report_runs"
    __table_args__ = {"schema": "ops"}
    report_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    report_type: Mapped[str] = mapped_column(String(40))
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    file_format: Mapped[str] = mapped_column(String(10))
    file_path: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    summary: Mapped[dict | None] = mapped_column(JSONB)
    # Report bytes (hosted instances have an ephemeral filesystem); NULL for reports made before 0005.
    content: Mapped[bytes | None] = mapped_column(LargeBinary)
    size_bytes: Mapped[int | None] = mapped_column(Integer)


# ----------------------------------------------------------------------------- ml
class ModelRun(Base):
    __tablename__ = "model_runs"
    __table_args__ = (Index("ix_ml_model_runs_name", "model_family", "trained_at"), {"schema": "ml"})
    model_run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    model_family: Mapped[str] = mapped_column(String(40))  # forecasting | churn | anomaly
    model_name: Mapped[str] = mapped_column(String(80))
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    data_cutoff: Mapped[date | None] = mapped_column(Date)
    params: Mapped[dict | None] = mapped_column(JSONB)
    metrics: Mapped[dict | None] = mapped_column(JSONB)
    evaluation: Mapped[dict | None] = mapped_column(JSONB)
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False)
    artifact_path: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


class ForecastPoint(Base):
    __tablename__ = "forecast_points"
    __table_args__ = (Index("ix_ml_forecast_run", "model_run_id", "forecast_date"), {"schema": "ml"})
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("ml.model_runs.model_run_id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(40))
    forecast_date: Mapped[date] = mapped_column(Date)
    point_type: Mapped[str] = mapped_column(String(12))  # backtest | forecast
    actual: Mapped[float | None] = mapped_column(Float)
    predicted: Mapped[float] = mapped_column(Float)
    lower_80: Mapped[float | None] = mapped_column(Float)
    upper_80: Mapped[float | None] = mapped_column(Float)
    lower_95: Mapped[float | None] = mapped_column(Float)
    upper_95: Mapped[float | None] = mapped_column(Float)


class ChurnScore(Base):
    __tablename__ = "churn_scores"
    __table_args__ = (Index("ix_ml_churn_prob", "model_run_id", "churn_probability"), {"schema": "ml"})
    model_run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("ml.model_runs.model_run_id", ondelete="CASCADE"), primary_key=True
    )
    customer_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    as_of_date: Mapped[date] = mapped_column(Date)
    churn_probability: Mapped[float] = mapped_column(Float)
    risk_tier: Mapped[str] = mapped_column(String(10))
    recency_days: Mapped[int | None] = mapped_column(Integer)
    orders_365d: Mapped[int | None] = mapped_column(Integer)
    revenue_365d: Mapped[float | None] = mapped_column(Float)
    top_drivers: Mapped[list | None] = mapped_column(JSONB)


class Anomaly(Base):
    __tablename__ = "anomalies"
    __table_args__ = (Index("ix_ml_anomalies_period", "period_start"), {"schema": "ml"})
    anomaly_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_run_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("ml.model_runs.model_run_id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(60))
    grain: Mapped[str] = mapped_column(String(10))  # day | week | month
    dimension: Mapped[str] = mapped_column(String(40))  # overall | region | category | product
    dimension_value: Mapped[str] = mapped_column(String(160))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    observed: Mapped[float] = mapped_column(Float)
    expected: Mapped[float] = mapped_column(Float)
    lower_bound: Mapped[float | None] = mapped_column(Float)
    upper_bound: Mapped[float | None] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(6))  # spike | drop
    severity: Mapped[str] = mapped_column(String(10))
    method: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict | None] = mapped_column(JSONB)
    possible_explanations: Mapped[list | None] = mapped_column(JSONB)
