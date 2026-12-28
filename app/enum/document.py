from enum import StrEnum


class DocumentType(StrEnum):
    """Enum for document type identifiers."""

    CIRCULATION_CARD = "circulation_card"
    INSURANCE_POLICY = "insurance_policy"
    INVOICE = "invoice"
    INVOICE_LETTER = "invoice_letter"
    CREDIT_CONTRACT = "credit_contract"
    AMORTIZATION_TABLE = "amortization_table"
    PLATES = "plates"
    INE = "ine"
    DRIVER_LICENSE = "driver_license"
    CONTRACT = "contract"
    PROMISSORY_NOTE = "promissory_note"
    PROOF_OF_ADDRESS = "proof_of_address"
    TAX_STATUS_CERTIFICATE = "tax_status_certificate"
    UNKNOWN = "unknown"


class DocumentCategory(StrEnum):
    """Enum for document ownership category (derived by the backend)."""

    PEGAZZO = "PEGAZZO"
    PEGAZZO_ASSOCIATE = "PEGAZZO_ASSOCIATE"
    THIRD_PARTY = "THIRD_PARTY"
    UNCLASSIFIED = "UNCLASSIFIED"


class DocumentAnalysisStatus(StrEnum):
    """Enum for document analysis lifecycle status.

    Status machine:
        not_analyzed → pending → processing → valid | review | rejected | failed
        review → accepted | rejected
        valid | accepted | rejected → superseded (when replaced by a newer document)
    Transitions are enforced by the analysis service (PGZ-124).
    """

    NOT_ANALYZED = "not_analyzed"
    PENDING = "pending"
    PROCESSING = "processing"
    VALID = "valid"
    REVIEW = "review"
    REJECTED = "rejected"
    FAILED = "failed"
    ACCEPTED = "accepted"
    SUPERSEDED = "superseded"


class DocumentErrorReason(StrEnum):
    """Enum for document analysis error reasons."""

    LOW_RESOLUTION = "low_resolution"
    BLURRY = "blurry"
    TOO_DARK = "too_dark"
    TOO_BRIGHT = "too_bright"
    UNREADABLE = "unreadable"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    STUCK = "stuck"
    WRONG_DOCUMENT = "wrong_document"
    CROSS_CHECK_CONFLICT = "cross_check_conflict"
    DOCUMENT_NOT_PROCESSABLE = "document_not_processable"
    AI_SERVICE_UNAVAILABLE = "ai_service_unavailable"
    EXTRACTION_FAILED = "extraction_failed"


class ExpirySource(StrEnum):
    """Where the expiry of an extracted document comes from."""

    PRINTED = "printed"
    RULE = "rule"
    NONE = "none"


class AnalysisStatus(StrEnum):
    """Lifecycle of a temporary document analysis."""

    UPLOADED = "uploaded"
    ANALYZING = "analyzing"
    ANALYZED = "analyzed"
    REJECTED = "rejected"
    FAILED = "failed"
    CONSUMED = "consumed"


class AnalysisEntityType(StrEnum):
    """Registration form a document is analyzed for."""

    CAR = "car"
    DRIVER = "driver"
    ASSOCIATE = "associate"
    GUARANTOR = "guarantor"


class AnalysisErrorCode(StrEnum):
    """Stable codes of the analysis responses that are not a document rejection."""

    PROVIDER_UNAVAILABLE = "provider_unavailable"
    AI_SERVICE_UNAVAILABLE = "ai_service_unavailable"
    EXTRACTION_FAILED = "extraction_failed"
    ANALYSIS_REJECTED = "analysis_rejected"
    ANALYSIS_ATTEMPTS_EXCEEDED = "analysis_attempts_exceeded"


class FieldCheck(StrEnum):
    """Result of the validation of one extracted field (``conflict`` comes from the level-2 cross-checks)."""

    PASS = "pass"
    FAIL = "fail"
    CORRECTED = "corrected"
    CONFLICT = "conflict"
    UNVERIFIED = "unverified"


class ValidationReason(StrEnum):
    """Stable reason codes of the level-1 validation (field and document level)."""

    FORMAT = "format"
    LENGTH = "length"
    OUT_OF_RANGE = "out_of_range"
    CHECK_DIGIT = "check_digit"
    VIN_CHECK_DIGIT = "vin_check_digit"
    UNKNOWN_BANK = "unknown_bank"
    UNREADABLE = "unreadable"
    MISSING = "missing"
    NOT_PRESENT = "not_present"
    NON_DATE_VALUE = "non_date_value"
    INCONSISTENT_BIRTH_DATE = "inconsistent_birth_date"
    INCONSISTENT_SEX = "inconsistent_sex"
    INCONSISTENT_OWNER_TYPE = "inconsistent_owner_type"
    AMOUNTS_MISMATCH = "amounts_mismatch"
    DATES_OUT_OF_ORDER = "dates_out_of_order"
    TYPE_MISMATCH = "type_mismatch"


class RejectionReason(StrEnum):
    """Why a document is not acceptable (the ``422`` reason of the analysis endpoint)."""

    WRONG_DOCUMENT = "wrong_document"
    MISSING_KEY_FIELDS = "missing_key_fields"
    VALIDATION_FAILED = "validation_failed"
    CROSS_CHECK_CONFLICT = "cross_check_conflict"


class ValidationWarningCode(StrEnum):
    """Stable code of a level-2 warning; the user-facing text is built by the frontend."""

    FIELD_FAILED = "field_failed"
    FIELD_UNVERIFIED = "field_unverified"
    INSURER_NOT_IN_CATALOG = "insurer_not_in_catalog"
    INSURER_AMBIGUOUS = "insurer_ambiguous"
    NAME_INITIALS_MISMATCH = "name_initials_mismatch"
    DOCUMENT_TOO_OLD = "document_too_old"
