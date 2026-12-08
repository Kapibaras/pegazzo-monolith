"""document_analysis: analysis claim, stored result and run count - PGZ-124

Revision ID: f2c8d4a6b1e3
Revises: e7a3c9d1f5b2
Create Date: 2026-12-06 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2c8d4a6b1e3'
down_revision: Union[str, Sequence[str], None] = 'e7a3c9d1f5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the columns used by the synchronous analysis endpoint."""
    op.add_column('document_analysis', sa.Column('analysis_started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('document_analysis', sa.Column('result', sa.JSON(), nullable=True))
    op.add_column('document_analysis', sa.Column('attempts', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    """Drop the synchronous analysis columns."""
    op.drop_column('document_analysis', 'attempts')
    op.drop_column('document_analysis', 'result')
    op.drop_column('document_analysis', 'analysis_started_at')
