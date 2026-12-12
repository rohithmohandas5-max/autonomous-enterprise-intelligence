"""widen anomaly method column

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-13 04:13:39.312988
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column('anomalies', 'method',
               existing_type=sa.VARCHAR(length=80),
               type_=sa.Text(),
               existing_nullable=False,
               schema='ml')


def downgrade() -> None:
    op.alter_column('anomalies', 'method',
               existing_type=sa.Text(),
               type_=sa.VARCHAR(length=80),
               existing_nullable=False,
               schema='ml')
