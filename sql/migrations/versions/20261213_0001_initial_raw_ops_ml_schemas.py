"""initial raw ops ml schemas

Revision ID: 0001
Revises:
Create Date: 2026-12-13 03:46:02.842691
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0001'
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for schema in ("raw", "ops", "ml"):
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    op.create_table('model_runs',
    sa.Column('model_run_id', sa.UUID(), nullable=False),
    sa.Column('model_family', sa.String(length=40), nullable=False),
    sa.Column('model_name', sa.String(length=80), nullable=False),
    sa.Column('trained_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('data_cutoff', sa.Date(), nullable=True),
    sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('evaluation', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('is_selected', sa.Boolean(), nullable=False),
    sa.Column('artifact_path', sa.Text(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('model_run_id', name=op.f('pk_model_runs')),
    schema='ml'
    )
    op.create_index('ix_ml_model_runs_name', 'model_runs', ['model_family', 'trained_at'], unique=False, schema='ml')
    op.create_table('ai_query_log',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('mode', sa.String(length=20), nullable=False),
    sa.Column('question', sa.Text(), nullable=True),
    sa.Column('generated_sql', sa.Text(), nullable=True),
    sa.Column('executed_sql', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('rejection_reason', sa.Text(), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=True),
    sa.Column('latency_ms', sa.Integer(), nullable=True),
    sa.Column('model', sa.String(length=60), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ai_query_log')),
    schema='ops'
    )
    op.create_table('kpi_snapshots',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=True),
    sa.Column('kpi_id', sa.String(length=60), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=False),
    sa.Column('period_end', sa.Date(), nullable=False),
    sa.Column('value', sa.Float(), nullable=True),
    sa.Column('captured_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_kpi_snapshots')),
    schema='ops'
    )
    op.create_index('ix_ops_kpi_snapshot', 'kpi_snapshots', ['kpi_id', 'captured_at'], unique=False, schema='ops')
    op.create_table('pipeline_runs',
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('flow_name', sa.String(length=60), nullable=False),
    sa.Column('trigger', sa.String(length=30), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('steps', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('run_id', name=op.f('pk_pipeline_runs')),
    schema='ops'
    )
    op.create_table('report_runs',
    sa.Column('report_id', sa.UUID(), nullable=False),
    sa.Column('report_type', sa.String(length=40), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=True),
    sa.Column('period_end', sa.Date(), nullable=True),
    sa.Column('file_format', sa.String(length=10), nullable=False),
    sa.Column('file_path', sa.Text(), nullable=False),
    sa.Column('generated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.PrimaryKeyConstraint('report_id', name=op.f('pk_report_runs')),
    schema='ops'
    )
    op.create_table('campaigns',
    sa.Column('campaign_id', sa.String(length=10), nullable=False),
    sa.Column('campaign_name', sa.String(length=160), nullable=False),
    sa.Column('marketing_channel', sa.String(length=40), nullable=False),
    sa.Column('target_region', sa.String(length=40), nullable=False),
    sa.Column('objective', sa.String(length=40), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=False),
    sa.Column('planned_budget', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('campaign_type', sa.String(length=40), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('campaign_id', name=op.f('pk_campaigns')),
    schema='raw'
    )
    op.create_table('customers',
    sa.Column('customer_id', sa.String(length=10), nullable=False),
    sa.Column('signup_date', sa.Date(), nullable=False),
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('segment', sa.String(length=30), nullable=False),
    sa.Column('acquisition_channel', sa.String(length=40), nullable=False),
    sa.Column('acquisition_campaign_id', sa.String(length=10), nullable=True),
    sa.Column('email_opt_in', sa.Boolean(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('customer_id', name=op.f('pk_customers')),
    schema='raw'
    )
    op.create_table('geography',
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('country_name', sa.String(length=80), nullable=False),
    sa.Column('region', sa.String(length=40), nullable=False),
    sa.Column('standard_delivery_days', sa.Integer(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('country_code', name=op.f('pk_geography')),
    schema='raw'
    )
    op.create_table('inventory_snapshots',
    sa.Column('snapshot_date', sa.Date(), nullable=False),
    sa.Column('product_id', sa.String(length=10), nullable=False),
    sa.Column('opening_units', sa.Integer(), nullable=False),
    sa.Column('units_received', sa.Integer(), nullable=False),
    sa.Column('units_demanded', sa.Integer(), nullable=False),
    sa.Column('units_backordered', sa.Integer(), nullable=False),
    sa.Column('closing_units', sa.Integer(), nullable=False),
    sa.Column('reorder_point', sa.Integer(), nullable=False),
    sa.Column('units_on_order', sa.Integer(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('closing_units >= 0', name=op.f('ck_inventory_snapshots_non_negative_stock')),
    sa.PrimaryKeyConstraint('snapshot_date', 'product_id', name=op.f('pk_inventory_snapshots')),
    schema='raw'
    )
    op.create_table('marketing_spend',
    sa.Column('campaign_id', sa.String(length=10), nullable=False),
    sa.Column('spend_date', sa.Date(), nullable=False),
    sa.Column('spend_usd', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('impressions', sa.BigInteger(), nullable=False),
    sa.Column('clicks', sa.BigInteger(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('spend_usd >= 0', name=op.f('ck_marketing_spend_non_negative_spend')),
    sa.PrimaryKeyConstraint('campaign_id', 'spend_date', name=op.f('pk_marketing_spend')),
    schema='raw'
    )
    op.create_table('order_items',
    sa.Column('order_item_id', sa.String(length=12), nullable=False),
    sa.Column('order_id', sa.String(length=12), nullable=False),
    sa.Column('product_id', sa.String(length=10), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('unit_list_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_order_items_positive_quantity')),
    sa.CheckConstraint('unit_price >= 0', name=op.f('ck_order_items_non_negative_price')),
    sa.PrimaryKeyConstraint('order_item_id', name=op.f('pk_order_items')),
    schema='raw'
    )
    op.create_index('ix_raw_order_items_order_id', 'order_items', ['order_id'], unique=False, schema='raw')
    op.create_table('orders',
    sa.Column('order_id', sa.String(length=12), nullable=False),
    sa.Column('customer_id', sa.String(length=10), nullable=False),
    sa.Column('order_ts', sa.DateTime(), nullable=False),
    sa.Column('channel_code', sa.String(length=8), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('discount_pct', sa.Numeric(precision=5, scale=2), nullable=False),
    sa.Column('shipping_fee', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('ship_date', sa.Date(), nullable=True),
    sa.Column('delivered_date', sa.Date(), nullable=True),
    sa.Column('promised_delivery_date', sa.Date(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('completed','shipped','processing','cancelled')", name=op.f('ck_orders_status_values')),
    sa.CheckConstraint('discount_pct BETWEEN 0 AND 100', name=op.f('ck_orders_discount_range')),
    sa.PrimaryKeyConstraint('order_id', name=op.f('pk_orders')),
    schema='raw'
    )
    op.create_index('ix_raw_orders_customer_id', 'orders', ['customer_id'], unique=False, schema='raw')
    op.create_index('ix_raw_orders_order_ts', 'orders', ['order_ts'], unique=False, schema='raw')
    op.create_table('payments',
    sa.Column('payment_id', sa.String(length=12), nullable=False),
    sa.Column('order_id', sa.String(length=12), nullable=False),
    sa.Column('payment_date', sa.Date(), nullable=False),
    sa.Column('payment_method', sa.String(length=30), nullable=False),
    sa.Column('amount_usd', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('payment_status', sa.String(length=20), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('payment_id', name=op.f('pk_payments')),
    schema='raw'
    )
    op.create_index('ix_raw_payments_order_id', 'payments', ['order_id'], unique=False, schema='raw')
    op.create_table('product_price_history',
    sa.Column('product_id', sa.String(length=10), nullable=False),
    sa.Column('effective_from', sa.Date(), nullable=False),
    sa.Column('effective_to', sa.Date(), nullable=True),
    sa.Column('list_price', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('unit_cost', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('effective_to IS NULL OR effective_to >= effective_from', name=op.f('ck_product_price_history_valid_range')),
    sa.CheckConstraint('list_price > 0', name=op.f('ck_product_price_history_positive_price')),
    sa.PrimaryKeyConstraint('product_id', 'effective_from', name=op.f('pk_product_price_history')),
    schema='raw'
    )
    op.create_table('products',
    sa.Column('product_id', sa.String(length=10), nullable=False),
    sa.Column('sku', sa.String(length=30), nullable=False),
    sa.Column('product_name', sa.String(length=160), nullable=False),
    sa.Column('category', sa.String(length=60), nullable=False),
    sa.Column('brand', sa.String(length=60), nullable=False),
    sa.Column('supplier_id', sa.String(length=10), nullable=False),
    sa.Column('launch_date', sa.Date(), nullable=False),
    sa.Column('base_return_rate', sa.Numeric(precision=6, scale=4), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('product_id', name=op.f('pk_products')),
    sa.UniqueConstraint('sku', name=op.f('uq_products_sku')),
    schema='raw'
    )
    op.create_table('public_holidays',
    sa.Column('holiday_date', sa.Date(), nullable=False),
    sa.Column('country_code', sa.String(length=2), nullable=False),
    sa.Column('holiday_name', sa.String(length=160), nullable=False),
    sa.Column('local_name', sa.String(length=160), nullable=True),
    sa.Column('is_global', sa.Boolean(), nullable=False),
    sa.Column('holiday_types', sa.String(length=120), nullable=True),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('holiday_date', 'country_code', 'holiday_name', name=op.f('pk_public_holidays')),
    schema='raw'
    )
    op.create_table('returns',
    sa.Column('return_id', sa.String(length=12), nullable=False),
    sa.Column('order_item_id', sa.String(length=12), nullable=False),
    sa.Column('order_id', sa.String(length=12), nullable=False),
    sa.Column('product_id', sa.String(length=10), nullable=False),
    sa.Column('return_date', sa.Date(), nullable=False),
    sa.Column('quantity_returned', sa.Integer(), nullable=False),
    sa.Column('refund_amount_usd', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('return_reason', sa.String(length=40), nullable=False),
    sa.Column('restocked', sa.Boolean(), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('quantity_returned > 0', name=op.f('ck_returns_positive_quantity')),
    sa.PrimaryKeyConstraint('return_id', name=op.f('pk_returns')),
    schema='raw'
    )
    op.create_table('sales_channels',
    sa.Column('channel_code', sa.String(length=8), nullable=False),
    sa.Column('channel_name', sa.String(length=60), nullable=False),
    sa.Column('channel_type', sa.String(length=20), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('channel_code', name=op.f('pk_sales_channels')),
    schema='raw'
    )
    op.create_table('suppliers',
    sa.Column('supplier_id', sa.String(length=10), nullable=False),
    sa.Column('supplier_name', sa.String(length=120), nullable=False),
    sa.Column('supplier_country_code', sa.String(length=2), nullable=False),
    sa.Column('standard_lead_time_days', sa.Integer(), nullable=False),
    sa.Column('reliability_score', sa.Numeric(precision=5, scale=3), nullable=False),
    sa.Column('_ingestion_run_id', sa.UUID(), nullable=False),
    sa.Column('_loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('supplier_id', name=op.f('pk_suppliers')),
    schema='raw'
    )
    op.create_table('anomalies',
    sa.Column('anomaly_id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('model_run_id', sa.UUID(), nullable=False),
    sa.Column('metric', sa.String(length=60), nullable=False),
    sa.Column('grain', sa.String(length=10), nullable=False),
    sa.Column('dimension', sa.String(length=40), nullable=False),
    sa.Column('dimension_value', sa.String(length=160), nullable=False),
    sa.Column('period_start', sa.Date(), nullable=False),
    sa.Column('period_end', sa.Date(), nullable=False),
    sa.Column('observed', sa.Float(), nullable=False),
    sa.Column('expected', sa.Float(), nullable=False),
    sa.Column('lower_bound', sa.Float(), nullable=True),
    sa.Column('upper_bound', sa.Float(), nullable=True),
    sa.Column('score', sa.Float(), nullable=False),
    sa.Column('direction', sa.String(length=6), nullable=False),
    sa.Column('severity', sa.String(length=10), nullable=False),
    sa.Column('method', sa.String(length=80), nullable=False),
    sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('possible_explanations', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.ForeignKeyConstraint(['model_run_id'], ['ml.model_runs.model_run_id'], name=op.f('fk_anomalies_model_run_id_model_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('anomaly_id', name=op.f('pk_anomalies')),
    schema='ml'
    )
    op.create_index('ix_ml_anomalies_period', 'anomalies', ['period_start'], unique=False, schema='ml')
    op.create_table('churn_scores',
    sa.Column('model_run_id', sa.UUID(), nullable=False),
    sa.Column('customer_id', sa.String(length=10), nullable=False),
    sa.Column('as_of_date', sa.Date(), nullable=False),
    sa.Column('churn_probability', sa.Float(), nullable=False),
    sa.Column('risk_tier', sa.String(length=10), nullable=False),
    sa.Column('recency_days', sa.Integer(), nullable=True),
    sa.Column('orders_365d', sa.Integer(), nullable=True),
    sa.Column('revenue_365d', sa.Float(), nullable=True),
    sa.Column('top_drivers', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.ForeignKeyConstraint(['model_run_id'], ['ml.model_runs.model_run_id'], name=op.f('fk_churn_scores_model_run_id_model_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('model_run_id', 'customer_id', name=op.f('pk_churn_scores')),
    schema='ml'
    )
    op.create_index('ix_ml_churn_prob', 'churn_scores', ['model_run_id', 'churn_probability'], unique=False, schema='ml')
    op.create_table('forecast_points',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('model_run_id', sa.UUID(), nullable=False),
    sa.Column('metric', sa.String(length=40), nullable=False),
    sa.Column('forecast_date', sa.Date(), nullable=False),
    sa.Column('point_type', sa.String(length=12), nullable=False),
    sa.Column('actual', sa.Float(), nullable=True),
    sa.Column('predicted', sa.Float(), nullable=False),
    sa.Column('lower_80', sa.Float(), nullable=True),
    sa.Column('upper_80', sa.Float(), nullable=True),
    sa.Column('lower_95', sa.Float(), nullable=True),
    sa.Column('upper_95', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['model_run_id'], ['ml.model_runs.model_run_id'], name=op.f('fk_forecast_points_model_run_id_model_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_forecast_points')),
    schema='ml'
    )
    op.create_index('ix_ml_forecast_run', 'forecast_points', ['model_run_id', 'forecast_date'], unique=False, schema='ml')
    op.create_table('data_quality_results',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('check_id', sa.String(length=100), nullable=False),
    sa.Column('check_name', sa.String(length=200), nullable=False),
    sa.Column('dimension', sa.String(length=30), nullable=False),
    sa.Column('dataset', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('severity', sa.String(length=10), nullable=False),
    sa.Column('observed_value', sa.Float(), nullable=True),
    sa.Column('threshold', sa.String(length=60), nullable=True),
    sa.Column('failing_rows', sa.BigInteger(), nullable=True),
    sa.Column('details', sa.Text(), nullable=True),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('checked_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['ops.pipeline_runs.run_id'], name=op.f('fk_data_quality_results_run_id_pipeline_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_data_quality_results')),
    schema='ops'
    )
    op.create_index('ix_ops_dq_checked', 'data_quality_results', ['checked_at'], unique=False, schema='ops')
    op.create_index('ix_ops_dq_run', 'data_quality_results', ['run_id'], unique=False, schema='ops')
    op.create_table('dataset_loads',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('dataset', sa.String(length=60), nullable=False),
    sa.Column('source_type', sa.String(length=20), nullable=False),
    sa.Column('source_uri', sa.Text(), nullable=False),
    sa.Column('checksum', sa.String(length=64), nullable=True),
    sa.Column('source_modified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('rows_read', sa.Integer(), nullable=False),
    sa.Column('duplicates_removed', sa.Integer(), nullable=False),
    sa.Column('rows_quarantined', sa.Integer(), nullable=False),
    sa.Column('rows_loaded', sa.Integer(), nullable=False),
    sa.Column('values_standardised', sa.Integer(), nullable=False),
    sa.Column('missing_values_filled', sa.Integer(), nullable=False),
    sa.Column('null_counts', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('columns', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('schema_hash', sa.String(length=64), nullable=True),
    sa.Column('schema_changed', sa.Boolean(), nullable=False),
    sa.Column('max_event_date', sa.Date(), nullable=True),
    sa.Column('notes', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('loaded_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['ops.pipeline_runs.run_id'], name=op.f('fk_dataset_loads_run_id_pipeline_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dataset_loads')),
    schema='ops'
    )
    op.create_index('ix_ops_dataset_loads_dataset', 'dataset_loads', ['dataset', 'loaded_at'], unique=False, schema='ops')
    op.create_table('quarantine_records',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('dataset', sa.String(length=60), nullable=False),
    sa.Column('rule', sa.String(length=80), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('record', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('quarantined_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['run_id'], ['ops.pipeline_runs.run_id'], name=op.f('fk_quarantine_records_run_id_pipeline_runs'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quarantine_records')),
    schema='ops'
    )
    op.create_index('ix_ops_quarantine_run', 'quarantine_records', ['run_id', 'dataset'], unique=False, schema='ops')


def downgrade() -> None:
    op.drop_index('ix_ops_quarantine_run', table_name='quarantine_records', schema='ops')
    op.drop_table('quarantine_records', schema='ops')
    op.drop_index('ix_ops_dataset_loads_dataset', table_name='dataset_loads', schema='ops')
    op.drop_table('dataset_loads', schema='ops')
    op.drop_index('ix_ops_dq_run', table_name='data_quality_results', schema='ops')
    op.drop_index('ix_ops_dq_checked', table_name='data_quality_results', schema='ops')
    op.drop_table('data_quality_results', schema='ops')
    op.drop_index('ix_ml_forecast_run', table_name='forecast_points', schema='ml')
    op.drop_table('forecast_points', schema='ml')
    op.drop_index('ix_ml_churn_prob', table_name='churn_scores', schema='ml')
    op.drop_table('churn_scores', schema='ml')
    op.drop_index('ix_ml_anomalies_period', table_name='anomalies', schema='ml')
    op.drop_table('anomalies', schema='ml')
    op.drop_table('suppliers', schema='raw')
    op.drop_table('sales_channels', schema='raw')
    op.drop_table('returns', schema='raw')
    op.drop_table('public_holidays', schema='raw')
    op.drop_table('products', schema='raw')
    op.drop_table('product_price_history', schema='raw')
    op.drop_index('ix_raw_payments_order_id', table_name='payments', schema='raw')
    op.drop_table('payments', schema='raw')
    op.drop_index('ix_raw_orders_order_ts', table_name='orders', schema='raw')
    op.drop_index('ix_raw_orders_customer_id', table_name='orders', schema='raw')
    op.drop_table('orders', schema='raw')
    op.drop_index('ix_raw_order_items_order_id', table_name='order_items', schema='raw')
    op.drop_table('order_items', schema='raw')
    op.drop_table('marketing_spend', schema='raw')
    op.drop_table('inventory_snapshots', schema='raw')
    op.drop_table('geography', schema='raw')
    op.drop_table('customers', schema='raw')
    op.drop_table('campaigns', schema='raw')
    op.drop_table('report_runs', schema='ops')
    op.drop_table('pipeline_runs', schema='ops')
    op.drop_index('ix_ops_kpi_snapshot', table_name='kpi_snapshots', schema='ops')
    op.drop_table('kpi_snapshots', schema='ops')
    op.drop_table('ai_query_log', schema='ops')
    op.drop_index('ix_ml_model_runs_name', table_name='model_runs', schema='ml')
    op.drop_table('model_runs', schema='ml')
