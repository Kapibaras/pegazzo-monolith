"""driver expulsion: expelled_at, expulsion_reason and expelled_by

* ``expelled_at`` / ``expulsion_reason`` / ``expelled_by`` record the expulsion of a driver (``status = EXPELLED``).
* ``expelled_by`` references ``user.username`` and is set to null when that user is deleted.

Revision ID: b8d2e6f4a9c1
Revises: e7a3c9d1f5b2
Create Date: 2026-12-08 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'b8d2e6f4a9c1'
down_revision: Union[str, Sequence[str], None] = 'e7a3c9d1f5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the expulsion columns to driver."""
    op.add_column('driver', sa.Column('expelled_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('driver', sa.Column('expulsion_reason', sa.Text(), nullable=True))
    op.add_column('driver', sa.Column('expelled_by', sa.String(length=30), nullable=True))
    op.create_foreign_key(
        'fk_driver_expelled_by_user', 'driver', 'user', ['expelled_by'], ['username'], ondelete='SET NULL'
    )


def downgrade() -> None:
    """Drop the expulsion columns; expelled drivers become SUSPENDED and their expulsion data is lost."""
    op.execute("UPDATE driver SET status = 'SUSPENDED' WHERE status = 'EXPELLED'")
    op.drop_constraint('fk_driver_expelled_by_user', 'driver', type_='foreignkey')
    op.drop_column('driver', 'expelled_by')
    op.drop_column('driver', 'expulsion_reason')
    op.drop_column('driver', 'expelled_at')
