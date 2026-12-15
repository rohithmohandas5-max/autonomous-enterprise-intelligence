"""Store generated report files in the database

Hosted instances have an ephemeral filesystem (files vanish on restart), so the report bytes are kept
in ``ops.report_runs.content``. Rows created before this migration keep ``content`` NULL and are still
served from ``REPORTS_DIR`` when the file exists.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-15 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('report_runs', sa.Column('content', postgresql.BYTEA(), nullable=True), schema='ops')
    op.add_column('report_runs', sa.Column('size_bytes', sa.Integer(), nullable=True), schema='ops')


def downgrade() -> None:
    op.drop_column('report_runs', 'size_bytes', schema='ops')
    op.drop_column('report_runs', 'content', schema='ops')
