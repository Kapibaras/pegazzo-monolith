from sqlalchemy import JSON, Boolean, CheckConstraint, Column, Date, ForeignKey, Index, Integer, Numeric, String, Table
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import DateTime

from app.database.base import Base

car_document_table = Table(
    "car_document",
    Base.metadata,
    Column("car_id", String(30), ForeignKey("car.id"), primary_key=True, nullable=False),
    Column("document_id", Integer, ForeignKey("document.id"), primary_key=True, nullable=False),
)

associate_car = Table(
    "associate_car",
    Base.metadata,
    Column("associate_id", Integer, ForeignKey("associate.id"), primary_key=True, nullable=False),
    Column("car_id", String(30), ForeignKey("car.id"), primary_key=True, nullable=False),
)


class Car(Base):
    """Car model class."""

    __tablename__ = "car"
    __table_args__ = (
        Index("ix_car_id_trgm", "id", postgresql_using="gin", postgresql_ops={"id": "gin_trgm_ops"}),
        Index("ix_car_make_trgm", "make", postgresql_using="gin", postgresql_ops={"make": "gin_trgm_ops"}),
        Index("ix_car_model_trgm", "model", postgresql_using="gin", postgresql_ops={"model": "gin_trgm_ops"}),
        CheckConstraint(
            "(legal_owner_type = 'PERSON' AND legal_owner_surnames IS NOT NULL) "
            "OR (legal_owner_type = 'COMPANY' AND legal_owner_surnames IS NULL)",
            name="ck_car_legal_owner_surnames_by_type",
        ),
    )
    id = Column(String(30), primary_key=True, nullable=False)
    status = Column(String(20), nullable=False)
    make = Column(String(50), nullable=False)
    model = Column(String(50), nullable=False)
    year = Column(String(4), nullable=False)
    color = Column(String(30), nullable=False)
    body_type = Column(String(30), nullable=False)
    engine_type = Column(String(30), nullable=False)
    transmission = Column(String(20), nullable=False)
    vin = Column(String(17), nullable=False, unique=True)
    engine_serial_number = Column(String(30), nullable=False)
    plate = Column(String(10), nullable=False, unique=True)
    odometer = Column(Integer, nullable=False)
    doors_number = Column(Integer, nullable=False)
    passengers_number = Column(Integer, nullable=False)
    unit_billing_value = Column(Numeric(12, 2), nullable=False)
    bill_number = Column(String(30), nullable=False)
    features = Column(JSON, nullable=False)
    details = Column(JSON, nullable=False)
    legal_owner_type = Column(String(10), nullable=False, server_default="PERSON")
    legal_owner_name = Column(String(150), nullable=False)
    legal_owner_surnames = Column(String(100), nullable=True)
    associate = relationship("Associate", secondary=associate_car, back_populates="cars")
    documents = relationship("Document", secondary=car_document_table)
    tires = relationship("CarTire", order_by="CarTire.position", cascade="all, delete-orphan", passive_deletes=True)
    insurance_policies = relationship(
        "CarInsurancePolicy",
        order_by="CarInsurancePolicy.id",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    battery_model = Column(String(20), nullable=False)
    battery_serial_number = Column(String(30), nullable=False)
    battery_date = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    is_financed_liquidated = Column(Boolean, nullable=False)
    financing_agency = Column(String(100), nullable=True)
    financing_purchase_date = Column(Date, nullable=True)
    financing_term_months = Column(Integer, nullable=True)
    financing_remaining_amount = Column(Numeric(12, 2), nullable=True)
    financing_contract_number = Column(String(50), nullable=True)
    agency_color = Column(String(30), nullable=True)
    agency_image = Column(String(512), nullable=True)
    photos = Column(ARRAY(String(512)), nullable=True)
    archived_at = Column(DateTime(timezone=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def notes(self) -> str | None:
        """Vehicle notes stored in `details.notes`."""
        notes = self.details.get("notes") if isinstance(self.details, dict) else None
        return notes if isinstance(notes, str) else None


class Insurance(Base):
    """Insurance model class. The name is unique ignoring case."""

    __tablename__ = "insurance"
    id = Column(Integer, primary_key=True, nullable=False)
    name = Column(String(50), nullable=False)
    email = Column(String(254), nullable=True)
    telephones = Column(ARRAY(String), nullable=False)


Index("uq_insurance_name_lower", func.lower(Insurance.name), unique=True)


class Associate(Base):
    """Associate model class."""

    __tablename__ = "associate"
    id = Column(Integer, primary_key=True, nullable=False)
    name = Column(String(50), nullable=False)
    surnames = Column(String(100), nullable=False)
    telephones = Column(ARRAY(String), nullable=False)
    cars = relationship("Car", secondary=associate_car, back_populates="associate")
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), default=func.now(), onupdate=func.now(), nullable=False)

    @property
    def car_count(self) -> int:
        """Number of cars linked to this associate."""
        return len(self.cars)


class OwnerAssociate(Base):
    """Associates that get the 'US' owner prefix in the internal car folio."""

    __tablename__ = "owner_associate"
    associate_id = Column(Integer, ForeignKey("associate.id"), primary_key=True, nullable=False)
