"""Car insurance policies: up to two policies per car and insurer email - PGZ-182

Revision ID: b5e1d7a3c9f2
Revises: f2c6a9d4e8b1
Create Date: 2026-12-09 19:00:00.000000

Upgrade:
- New table car_insurance_policy. Every car with a policy gets one row copied from its policy columns: origin
  PARTICULAR, the old policy_type text (the coverage, e.g. "Amplia") goes to coverage_package,
  policy_expiration_date to expiration_date as is. Cars without a policy (NULL columns, only possible after a
  downgrade) get none.
- Drops policy_number, insurance_provider_id, policy_expiration_date and policy_type from car.
- New nullable column insurance.email and a unique index on lower(insurance.name). Fails listing the duplicated
  names, ignoring case.

Downgrade (lossy):
- The four car columns come back nullable, filled from each car's first PLATFORM policy, otherwise its first
  policy. policy_type is restored from coverage_package, cut to 20 characters. Cars without policies keep NULL.
- The second policy, origin, start_date and the agent contact are lost.
- insurance.email is dropped with its data.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'b5e1d7a3c9f2'
down_revision: Union[str, Sequence[str], None] = 'f2c6a9d4e8b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def duplicated_names(names: list[str]) -> list[str]:
    """Return the insurer names that repeat another one ignoring case and surrounding spaces, sorted."""
    seen: dict[str, str] = {}
    duplicated: set[str] = set()
    for name in names:
        key = name.strip().casefold()
        if key in seen:
            duplicated.update({seen[key], name})
        else:
            seen[key] = name
    return sorted(duplicated)


def upgrade() -> None:
    """Move the car policy to car_insurance_policy and add the insurer email and unique name."""
    conn = op.get_bind()

    duplicated = duplicated_names([row[0] for row in conn.execute(sa.text('SELECT name FROM insurance'))])
    if duplicated:
        raise RuntimeError(
            f'Duplicated insurance provider names {duplicated}; rename or merge them before upgrading'
        )

    op.create_table(
        'car_insurance_policy',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('car_id', sa.String(length=30), nullable=False),
        sa.Column('insurance_provider_id', sa.Integer(), nullable=False),
        sa.Column('policy_number', sa.String(length=30), nullable=False),
        sa.Column('origin', sa.String(length=20), nullable=False),
        sa.Column('coverage_package', sa.String(length=50), nullable=True),
        sa.Column('start_date', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expiration_date', sa.DateTime(timezone=True), nullable=False),
        sa.Column('agent_name', sa.String(length=100), nullable=True),
        sa.Column('agent_phone', sa.String(length=20), nullable=True),
        sa.Column('agent_email', sa.String(length=254), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['car_id'], ['car.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['insurance_provider_id'], ['insurance.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_car_insurance_policy_car_id', 'car_insurance_policy', ['car_id'])
    op.create_index('ix_car_insurance_policy_insurance_provider_id', 'car_insurance_policy', ['insurance_provider_id'])

    op.execute(
        """
        INSERT INTO car_insurance_policy (
            car_id, insurance_provider_id, policy_number, origin, coverage_package, expiration_date,
            created_at, updated_at
        )
        SELECT id, insurance_provider_id, policy_number, 'PARTICULAR', NULLIF(TRIM(policy_type), ''),
            policy_expiration_date, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM car
        WHERE policy_number IS NOT NULL AND insurance_provider_id IS NOT NULL AND policy_expiration_date IS NOT NULL
        """
    )

    op.drop_column('car', 'policy_type')
    op.drop_column('car', 'policy_expiration_date')
    op.drop_column('car', 'insurance_provider_id')
    op.drop_column('car', 'policy_number')

    op.add_column('insurance', sa.Column('email', sa.String(length=254), nullable=True))
    op.create_index('uq_insurance_name_lower', 'insurance', [sa.text('lower(name)')], unique=True)


def downgrade() -> None:
    """Restore the car policy columns from the policies table as far as the data allows."""
    op.drop_index('uq_insurance_name_lower', table_name='insurance')
    op.drop_column('insurance', 'email')

    op.add_column('car', sa.Column('policy_number', sa.String(length=30), nullable=True))
    op.add_column('car', sa.Column('insurance_provider_id', sa.Integer(), nullable=True))
    op.add_column('car', sa.Column('policy_expiration_date', sa.DateTime(timezone=True), nullable=True))
    op.add_column('car', sa.Column('policy_type', sa.String(length=20), nullable=True))

    first_policy = """
        SELECT p.id FROM car_insurance_policy p WHERE p.car_id = car.id
        ORDER BY CASE WHEN p.origin = 'PLATFORM' THEN 0 ELSE 1 END, p.id LIMIT 1
    """
    for column, value in (
        ('policy_number', 'policy_number'),
        ('insurance_provider_id', 'insurance_provider_id'),
        ('policy_expiration_date', 'expiration_date'),
        ('policy_type', 'SUBSTR(coverage_package, 1, 20)'),
    ):
        op.execute(
            f'UPDATE car SET {column} = (SELECT {value} FROM car_insurance_policy WHERE id = ({first_policy}))'
        )

    op.create_foreign_key('car_insurance_provider_id_fkey', 'car', 'insurance', ['insurance_provider_id'], ['id'])

    op.drop_index('ix_car_insurance_policy_insurance_provider_id', table_name='car_insurance_policy')
    op.drop_index('ix_car_insurance_policy_car_id', table_name='car_insurance_policy')
    op.drop_table('car_insurance_policy')
