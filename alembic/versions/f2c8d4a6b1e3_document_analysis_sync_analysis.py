"""document_analysis: analysis claim, stored result, run count and provider calls - PGZ-124

Revision ID: f2c8d4a6b1e3
Revises: f2c6a9d4e8b1
Create Date: 2026-12-06 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'f2c8d4a6b1e3'
down_revision: Union[str, Sequence[str], None] = 'f2c6a9d4e8b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the columns used by the synchronous analysis endpoint."""
    op.add_column('document_analysis', sa.Column('analysis_started_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('document_analysis', sa.Column('result', sa.JSON(), nullable=True))
    op.add_column('document_analysis', sa.Column('attempts', sa.Integer(), server_default='0', nullable=False))
    op.add_column('document_analysis', sa.Column('provider_calls', sa.JSON(), nullable=True))
    op.create_check_constraint(
        'ck_document_analysis_analyzing_started_at',
        'document_analysis',
        "status <> 'analyzing' OR analysis_started_at IS NOT NULL",
    )


def downgrade() -> None:
    """Drop the synchronous analysis columns."""
    op.drop_constraint('ck_document_analysis_analyzing_started_at', 'document_analysis', type_='check')
    op.drop_column('document_analysis', 'provider_calls')
    op.drop_column('document_analysis', 'attempts')
    op.drop_column('document_analysis', 'result')
    op.drop_column('document_analysis', 'analysis_started_at')
