"""AI provider usage accounting and response cache

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14 05:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'ai_usage',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('provider', sa.String(length=30), nullable=False),
        sa.Column('model', sa.String(length=80), nullable=True),
        sa.Column('purpose', sa.String(length=30), nullable=False),
        sa.Column('provider_call', sa.Boolean(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('prompt_tokens', sa.Integer(), nullable=True),
        sa.Column('output_tokens', sa.Integer(), nullable=True),
        sa.Column('thought_tokens', sa.Integer(), nullable=True),
        sa.Column('total_tokens', sa.Integer(), nullable=True),
        sa.Column('tokens_estimated', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('latency_ms', sa.Integer(), nullable=True),
        sa.Column('retry_after_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_ai_usage')),
        schema='ops',
    )
    op.create_index('ix_ops_ai_usage_created', 'ai_usage', ['created_at'], unique=False, schema='ops')
    op.create_table(
        'ai_response_cache',
        sa.Column('cache_key', sa.String(length=64), nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('data_version', sa.String(length=80), nullable=False),
        sa.Column('model', sa.String(length=80), nullable=True),
        sa.Column('response', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('hits', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.PrimaryKeyConstraint('cache_key', name=op.f('pk_ai_response_cache')),
        schema='ops',
    )


def downgrade() -> None:
    op.drop_table('ai_response_cache', schema='ops')
    op.drop_index('ix_ops_ai_usage_created', table_name='ai_usage', schema='ops')
    op.drop_table('ai_usage', schema='ops')
