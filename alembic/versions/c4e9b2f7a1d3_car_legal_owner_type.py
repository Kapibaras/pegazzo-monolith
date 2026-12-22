"""car legal owner type: person or company owners - PGZ-207

Revision ID: c4e9b2f7a1d3
Revises: a8e4c2f6d9b1
Create Date: 2026-12-22 12:00:00.000000

Upgrade: adds legal_owner_type (existing cars become PERSON), makes legal_owner_surnames nullable, widens
legal_owner_name to 150 characters and adds ck_car_legal_owner_surnames_by_type (a person has surnames, a
company has none).
Downgrade: fails listing the cars it cannot keep (company owners or names over 50 characters); otherwise
restores the previous columns.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'c4e9b2f7a1d3'
down_revision: Union[str, Sequence[str], None] = 'a8e4c2f6d9b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('car', sa.Column('legal_owner_type', sa.String(length=10), server_default='PERSON', nullable=False))
    op.alter_column('car', 'legal_owner_name', existing_type=sa.String(length=50), type_=sa.String(length=150))
    op.alter_column('car', 'legal_owner_surnames', existing_type=sa.String(length=100), nullable=True)
    op.create_check_constraint(
        'ck_car_legal_owner_surnames_by_type',
        'car',
        "(legal_owner_type = 'PERSON' AND legal_owner_surnames IS NOT NULL) "
        "OR (legal_owner_type = 'COMPANY' AND legal_owner_surnames IS NULL)",
    )


def downgrade() -> None:
    """Downgrade schema."""
    blocking = op.get_bind().execute(
        sa.text(
            "SELECT id FROM car WHERE legal_owner_type = 'COMPANY' OR length(legal_owner_name) > 50 ORDER BY id LIMIT 20",
        ),
    ).scalars().all()
    if blocking:
        raise RuntimeError(f"cars with a company owner or a legal owner name over 50 characters: {', '.join(blocking)}")
    op.drop_constraint('ck_car_legal_owner_surnames_by_type', 'car', type_='check')
    op.alter_column('car', 'legal_owner_surnames', existing_type=sa.String(length=100), nullable=False)
    op.alter_column('car', 'legal_owner_name', existing_type=sa.String(length=150), type_=sa.String(length=50))
    op.drop_column('car', 'legal_owner_type')
