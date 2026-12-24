"""car identity section: later-section columns nullable - PGZ-183

Revision ID: d7a3e5c1b9f4
Revises: c4e9b2f7a1d3
Create Date: 2026-12-22 18:00:00.000000

Upgrade: a car is created by its identity section, so the invoice, financing, battery and passengers columns
become nullable until their sections are saved.
Downgrade: fails listing the cars with any of those columns empty; otherwise makes them required again.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'd7a3e5c1b9f4'
down_revision: Union[str, Sequence[str], None] = 'c4e9b2f7a1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    'passengers_number': sa.Integer(),
    'unit_billing_value': sa.Numeric(precision=12, scale=2),
    'bill_number': sa.String(length=30),
    'battery_model': sa.String(length=20),
    'battery_serial_number': sa.String(length=30),
    'battery_date': sa.DateTime(timezone=True),
    'is_financed_liquidated': sa.Boolean(),
}


def upgrade() -> None:
    """Upgrade schema."""
    for name, type_ in COLUMNS.items():
        op.alter_column('car', name, existing_type=type_, nullable=True)


def downgrade() -> None:
    """Downgrade schema."""
    empty = ' OR '.join(f'{name} IS NULL' for name in COLUMNS)
    blocking = op.get_bind().execute(sa.text(f"SELECT id FROM car WHERE {empty} ORDER BY id LIMIT 20")).scalars().all()
    if blocking:
        raise RuntimeError(f"cars without invoice, battery or passengers data: {', '.join(blocking)}")
    for name, type_ in COLUMNS.items():
        op.alter_column('car', name, existing_type=type_, nullable=False)
