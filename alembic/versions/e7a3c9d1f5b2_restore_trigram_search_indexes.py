"""Restore trigram GIN indexes for car and driver search - PGZ-186

Revision ID: e7a3c9d1f5b2
Revises: b9d5f2a7c3e1
Create Date: 2026-11-30 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

revision: str = 'e7a3c9d1f5b2'
down_revision: Union[str, Sequence[str], None] = 'b9d5f2a7c3e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXES = (
    ('ix_car_id_trgm', 'car', 'id'),
    ('ix_car_make_trgm', 'car', 'make'),
    ('ix_car_model_trgm', 'car', 'model'),
    ('ix_driver_id_trgm', 'driver', 'id'),
    ('ix_driver_name_trgm', 'driver', 'name'),
    ('ix_driver_surnames_trgm', 'driver', 'surnames'),
)


def upgrade() -> None:
    """Create the trigram indexes used by the car and driver search."""
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
    for name, table, column in _INDEXES:
        op.create_index(
            name, table, [column], unique=False, postgresql_using='gin', postgresql_ops={column: 'gin_trgm_ops'}
        )


def downgrade() -> None:
    """Drop the trigram indexes."""
    for name, table, column in reversed(_INDEXES):
        op.drop_index(name, table_name=table, postgresql_using='gin', postgresql_ops={column: 'gin_trgm_ops'})
