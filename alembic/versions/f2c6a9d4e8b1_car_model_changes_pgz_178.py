"""Car model changes: statuses, transmission, tires, agency color and removed fields - PGZ-178

Revision ID: f2c6a9d4e8b1
Revises: e7a3c9d1f5b2
Create Date: 2026-12-02 18:00:00.000000

Upgrade:
- status: ACTIVE / INACTIVE -> AVAILABLE, IN_MAINTENANCE -> IN_REPAIR, any row with archived_at -> ARCHIVED.
- transmission: free text -> TM / TA / TA_CVT (see TRANSMISSION_CODES). Fails listing the unknown values.
- New nullable columns agency_color and financing_contract_number.
- New table car_tire; tire_specification is copied to the four positions of every car, then dropped.
- Drops unit_value, public_vehicle_registry and alta_public_vehicle_registry.

Downgrade (lossy):
- status: AVAILABLE / RENTED -> ACTIVE, IN_REPAIR -> IN_MAINTENANCE, ARCHIVED -> INACTIVE (archived_at is kept).
  The original ACTIVE / INACTIVE distinction is lost.
- transmission: TA / TA_CVT -> Automatic, TM -> Manual. The original free text is lost.
- tire_specification comes back nullable (it was NOT NULL) and is restored from the FL tire; tire brand and
  mileage are lost.
- unit_value, public_vehicle_registry and alta_public_vehicle_registry come back nullable and empty.
- agency_color and financing_contract_number are dropped with their data.
"""
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = 'f2c6a9d4e8b1'
down_revision: Union[str, Sequence[str], None] = 'e7a3c9d1f5b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TIRE_POSITIONS = ('FL', 'FR', 'RL', 'RR')

TRANSMISSION_CODES = {
    'automatic': 'TA',
    'automatico': 'TA',
    'automatica': 'TA',
    'auto': 'TA',
    'ta': 'TA',
    'at': 'TA',
    'manual': 'TM',
    'estandar': 'TM',
    'standard': 'TM',
    'tm': 'TM',
    'mt': 'TM',
    'cvt': 'TA_CVT',
}


def transmission_code(value: str | None) -> str | None:
    """Return the TM / TA / TA_CVT code of a legacy transmission text, ignoring case, accents and spaces."""
    if value is None:
        return None
    key = unicodedata.normalize('NFKD', value.strip()).encode('ascii', 'ignore').decode('ascii').casefold()
    return TRANSMISSION_CODES.get(key)


def unknown_transmissions(values: list[str | None]) -> list[str | None]:
    """Return the values that have no transmission code, in their original form."""
    return [value for value in values if transmission_code(value) is None]


def upgrade() -> None:
    """Apply the PGZ-178 car model changes."""
    conn = op.get_bind()

    values = [row[0] for row in conn.execute(sa.text('SELECT DISTINCT transmission FROM car'))]
    unknown = unknown_transmissions(values)
    if unknown:
        raise RuntimeError(
            f'Unknown car transmission values {sorted(unknown, key=str)}; '
            'normalize them to a value of TRANSMISSION_CODES before upgrading'
        )
    for value in values:
        conn.execute(
            sa.text('UPDATE car SET transmission = :code WHERE transmission = :value'),
            {'code': transmission_code(value), 'value': value},
        )

    op.execute(
        """
        UPDATE car SET status = CASE
            WHEN archived_at IS NOT NULL THEN 'ARCHIVED'
            WHEN status IN ('ACTIVE', 'INACTIVE') THEN 'AVAILABLE'
            WHEN status = 'IN_MAINTENANCE' THEN 'IN_REPAIR'
            ELSE status
        END
        """
    )

    op.add_column('car', sa.Column('financing_contract_number', sa.String(length=50), nullable=True))
    op.add_column('car', sa.Column('agency_color', sa.String(length=30), nullable=True))

    op.create_table(
        'car_tire',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('car_id', sa.String(length=30), nullable=False),
        sa.Column('position', sa.String(length=2), nullable=False),
        sa.Column('brand', sa.String(length=50), nullable=True),
        sa.Column('mileage_km', sa.Integer(), nullable=True),
        sa.Column('specification', sa.String(length=20), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('mileage_km >= 0', name='ck_car_tire_mileage_km_non_negative'),
        sa.ForeignKeyConstraint(['car_id'], ['car.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('car_id', 'position', name='uq_car_tire_car_position'),
    )
    positions = ' UNION ALL '.join(f"SELECT '{position}' AS position" for position in TIRE_POSITIONS)
    op.execute(
        f"""
        INSERT INTO car_tire (car_id, position, specification, created_at, updated_at)
        SELECT car.id, p.position, NULLIF(TRIM(car.tire_specification), ''), CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        FROM car CROSS JOIN ({positions}) AS p
        """
    )

    op.drop_column('car', 'tire_specification')
    op.drop_column('car', 'alta_public_vehicle_registry')
    op.drop_column('car', 'public_vehicle_registry')
    op.drop_column('car', 'unit_value')


def downgrade() -> None:
    """Revert the PGZ-178 car model changes as far as the data allows."""
    op.add_column('car', sa.Column('unit_value', sa.Numeric(precision=12, scale=2), nullable=True))
    op.add_column('car', sa.Column('public_vehicle_registry', sa.String(length=30), nullable=True))
    op.add_column('car', sa.Column('alta_public_vehicle_registry', sa.DateTime(timezone=True), nullable=True))
    op.add_column('car', sa.Column('tire_specification', sa.String(length=20), nullable=True))

    op.execute(
        """
        UPDATE car SET tire_specification = (
            SELECT specification FROM car_tire WHERE car_tire.car_id = car.id AND car_tire.position = 'FL'
        )
        """
    )
    op.drop_table('car_tire')

    op.drop_column('car', 'agency_color')
    op.drop_column('car', 'financing_contract_number')

    op.execute(
        """
        UPDATE car SET status = CASE
            WHEN status IN ('AVAILABLE', 'RENTED') THEN 'ACTIVE'
            WHEN status = 'IN_REPAIR' THEN 'IN_MAINTENANCE'
            WHEN status = 'ARCHIVED' THEN 'INACTIVE'
            ELSE status
        END
        """
    )
    op.execute(
        """
        UPDATE car SET transmission = CASE
            WHEN transmission IN ('TA', 'TA_CVT') THEN 'Automatic'
            WHEN transmission = 'TM' THEN 'Manual'
            ELSE transmission
        END
        """
    )
