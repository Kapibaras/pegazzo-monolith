from sqlalchemy import CheckConstraint, Column, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.sql import func
from sqlalchemy.types import DateTime

from app.database.base import Base


class CarTire(Base):
    """A tire of a car, one per position (`TirePosition`)."""

    __tablename__ = "car_tire"
    __table_args__ = (
        UniqueConstraint("car_id", "position", name="uq_car_tire_car_position"),
        CheckConstraint("mileage_km >= 0", name="ck_car_tire_mileage_km_non_negative"),
    )
    id = Column(Integer, primary_key=True, nullable=False)
    car_id = Column(String(30), ForeignKey("car.id", ondelete="CASCADE"), nullable=False)
    position = Column(String(2), nullable=False)
    brand = Column(String(50), nullable=True)
    mileage_km = Column(Integer, nullable=True)
    specification = Column(String(20), nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False)
