"""document.url unique: one document per stored file - PGZ-187

Revision ID: a8e4c2f6d9b1
Revises: b5e1d7a3c9f2
Create Date: 2026-12-16 18:00:00.000000

Upgrade: adds the unique constraint uq_document_url. Fails listing the duplicated URLs if any exist.
Downgrade: drops the constraint.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'a8e4c2f6d9b1'
down_revision: Union[str, Sequence[str], None] = 'b5e1d7a3c9f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    duplicated = op.get_bind().execute(
        sa.text("SELECT url, count(*) FROM document GROUP BY url HAVING count(*) > 1 ORDER BY url LIMIT 20"),
    ).all()
    if duplicated:
        listed = ", ".join(f"{url} ({count})" for url, count in duplicated)
        raise RuntimeError(f"document.url has duplicated values, resolve them before upgrading: {listed}")
    op.create_unique_constraint('uq_document_url', 'document', ['url'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('uq_document_url', 'document', type_='unique')
