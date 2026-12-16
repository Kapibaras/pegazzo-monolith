import uuid

from sqlalchemy import JSON, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, Numeric, String, Uuid
from sqlalchemy.sql import func

from app.database.base import Base
from app.enum.document import AnalysisStatus


class DocumentAnalysis(Base):
    """Temporary analysis of uploaded files, before the entity they belong to exists."""

    __tablename__ = "document_analysis"

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    declared_type = Column(String(40), nullable=False)
    files = Column(JSON, nullable=False)
    status = Column(String(20), nullable=False, default=AnalysisStatus.UPLOADED.value)
    reason = Column(String(50), nullable=True)

    detected_type = Column(String(40), nullable=True)
    extracted_fields = Column(JSON, nullable=True)
    prefill = Column(JSON, nullable=True)
    model_version = Column(String(50), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    estimated_cost = Column(Numeric(10, 6), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    analysis_started_at = Column(DateTime(timezone=True), nullable=True)
    result = Column(JSON, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    provider_calls = Column(JSON, nullable=True)

    created_by = Column(String(30), ForeignKey("user.username", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=func.now(), nullable=False)
    analyzed_at = Column(DateTime(timezone=True), nullable=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_document_analysis_status_created_at", "status", "created_at"),
        CheckConstraint(
            "status <> 'analyzing' OR analysis_started_at IS NOT NULL",
            name="ck_document_analysis_analyzing_started_at",
        ),
    )
