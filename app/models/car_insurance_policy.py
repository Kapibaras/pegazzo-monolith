from sqlalchemy import Column, ForeignKey, Integer, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import DateTime

from app.database.base import Base


class CarInsurancePolicy(Base):
    """An insurance policy of a car (`InsurancePolicyOrigin`), at most `InsurancePolicyConfig.MAX_PER_CAR` per car."""

    __tablename__ = "car_insurance_policy"
    id = Column(Integer, primary_key=True, nullable=False)
    car_id = Column(String(30), ForeignKey("car.id", ondelete="CASCADE"), nullable=False, index=True)
    insurance_provider_id = Column(Integer, ForeignKey("insurance.id"), nullable=False, index=True)
    insurance_provider = relationship("Insurance")
    policy_number = Column(String(30), nullable=False)
    origin = Column(String(20), nullable=False)
    coverage_package = Column(String(50), nullable=True)
    start_date = Column(DateTime(timezone=True), nullable=True)
    expiration_date = Column(DateTime(timezone=True), nullable=False)
    agent_name = Column(String(100), nullable=True)
    agent_phone = Column(String(20), nullable=True)
    agent_email = Column(String(254), nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False)
