"""document_analysis.created_by nullable with ON DELETE SET NULL

Revision ID: d4f9b2c6a1e8
Revises: c3e8a1f5d7b2
Create Date: 2026-11-29 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'd4f9b2c6a1e8'
down_revision: Union[str, Sequence[str], None] = 'c3e8a1f5d7b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Let a user be deleted: their analyses keep no creator."""
    op.drop_constraint('document_analysis_created_by_fkey', 'document_analysis', type_='foreignkey')
    op.alter_column('document_analysis', 'created_by', existing_type=sa.String(length=30), nullable=True)
    op.create_foreign_key(
        'fk_document_analysis_created_by_user',
        'document_analysis',
        'user',
        ['created_by'],
        ['username'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    """Restore the required creator without ON DELETE."""
    op.drop_constraint('fk_document_analysis_created_by_user', 'document_analysis', type_='foreignkey')
    op.execute('DELETE FROM document_analysis WHERE created_by IS NULL')
    op.alter_column('document_analysis', 'created_by', existing_type=sa.String(length=30), nullable=False)
    op.create_foreign_key('document_analysis_created_by_fkey', 'document_analysis', 'user', ['created_by'], ['username'])
