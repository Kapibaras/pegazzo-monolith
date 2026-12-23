import json
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio.to_thread
from botocore.exceptions import ClientError
from sqlalchemy import inspect as sa_inspect

from app.auth import AuthUser
from app.config import AI, UPLOADS
from app.config.constants import AnalysisConfig, DocumentConfig
from app.documents.analysis import (
    FAILURE_RESPONSES,
    NO_MANUAL_ENTRY_REASONS,
    AnalysisOutcome,
    failure_code,
    rejected_body,
    respond,
    success_body,
    unavailable_body,
)
from app.documents.extraction import DocumentExtractor, ExtractionFile, ExtractionResult
from app.documents.extraction.classifier import classify_provider_error
from app.documents.extraction.errors import ProviderErrorClass
from app.documents.extraction.retry import ExtractionRun, extract_with_retries
from app.documents.quality import QualityGate
from app.documents.registry import (
    REGISTRATION_DOCUMENT_TYPES,
    get_doc_type_spec,
    get_max_files,
    is_ai_analyzable,
    is_valid_for_entity,
)
from app.documents.validation import validate_level1
from app.documents.validation.engine import FieldResult, Level1Result
from app.documents.validation.level2 import validate_level2
from app.documents.validation.mapping import document_values
from app.documents.validation.protection import registration_fields_requiring_owner, section_fields_requiring_owner
from app.enum.auth import Role
from app.enum.crm import DocumentEntityType
from app.enum.document import (
    AnalysisEntityType,
    AnalysisErrorCode,
    AnalysisStatus,
    DocumentAnalysisStatus,
    DocumentCategory,
    ExpirySource,
    RejectionReason,
)
from app.errors.document import InvalidContentTypeException
from app.errors.document_analysis import (
    AnalysisConsumedException,
    AnalysisDuplicatedException,
    AnalysisFileChangedException,
    AnalysisFileInvalidException,
    AnalysisFileMissingException,
    AnalysisInProgressException,
    AnalysisNotAnalyzedException,
    AnalysisNotFoundException,
    DeclaredTypeMismatchException,
    DocumentTypeNotAllowedException,
    DocumentTypeNotAnalyzableException,
    EntityNotFoundException,
    ManualEntryNotAllowedException,
    ManualEntryRequiresOwnerException,
    TooManyFilesException,
)
from app.errors.upload import UploadedFileMismatchException
from app.models.document import Document
from app.models.document_analysis import DocumentAnalysis
from app.repositories.document import DocumentRepository
from app.repositories.document_analysis import DocumentAnalysisRepository
from app.schemas.document import ALLOWED_CONTENT_TYPES, extension_for
from app.schemas.document_analysis import (
    AnalysisUploadSchema,
    AnalysisUploadUrlRequestSchema,
    AnalysisUploadUrlResponseSchema,
    AnalyzeRequestSchema,
)
from app.services.uploads import check_declared_size
from app.storage import r2
from app.utils.logging_config import logger

TMP_PREFIX = "tmp/analysis"
NOT_CHARGED_ERROR_CLASSES = frozenset(
    {ProviderErrorClass.QUOTA_OR_BILLING, ProviderErrorClass.CONFIGURATION, ProviderErrorClass.CIRCUIT_OPEN},
)


def temp_key(analysis_id: uuid.UUID, index: int, content_type: str) -> str:
    """Return the storage key (without ``private/``) of one temporary file of an analysis."""
    return f"{TMP_PREFIX}/{analysis_id}/{index}.{extension_for(content_type)}"


@dataclass(frozen=True)
class FinalValues:
    """What the person saved in the section for one analysis: the confirmed fields and the expiry date."""

    fields: dict[str, Any] = field(default_factory=dict)
    expiry_date: datetime | None = None


@dataclass
class PromotionResult:
    """Outcome of ``promote_analyses``: what to clean up after the caller's commit or rollback."""

    documents: list[Document] = field(default_factory=list)
    temp_keys: list[str] = field(default_factory=list)
    final_keys: list[str] = field(default_factory=list)


def _field_results(analysis: DocumentAnalysis) -> dict[str, FieldResult]:
    return {name: FieldResult.from_dict(data) for name, data in (analysis.extracted_fields or {}).items()}


def _caller_results(analyses: Iterable[DocumentAnalysis], caller: AuthUser) -> list[tuple[str, dict[str, FieldResult]]]:
    return [
        (analysis.declared_type, _field_results(analysis))
        for analysis in analyses
        if analysis.status == AnalysisStatus.ANALYZED.value and analysis.created_by == caller.username
    ]


def section_final_values(
    entity_type: DocumentEntityType,
    analyses: Iterable[DocumentAnalysis],
    form_values: Mapping[str, Any],
    expiry_dates: Mapping[uuid.UUID, datetime | None],
) -> dict[uuid.UUID, FinalValues]:
    """Return what a section saved for each analysis: its form values keyed by the extracted fields, and the expiry date."""
    return {
        analysis.id: FinalValues(
            fields=document_values(analysis.declared_type, entity_type.value, _field_results(analysis), form_values),
            expiry_date=expiry_dates.get(analysis.id),
        )
        for analysis in analyses
    }


def finalize_promotion(result: PromotionResult) -> None:
    """After the caller committed: delete the temporary files (best effort; the R2 lifecycle rule is the safety net)."""
    r2.delete_documents_best_effort(result.temp_keys)


def rollback_promotion(result: PromotionResult) -> None:
    """After the caller rolled back: delete the copied final files (best effort). Temporary files stay for a retry."""
    r2.delete_documents_best_effort(result.final_keys)


def _evaluation_fields(ai_fields: dict[str, Any] | None, saved: dict[str, Any]) -> dict[str, Any]:
    """Return ``{field: {"value": <AI>, "check": <AI check>, "final": <saved>}}`` (evaluation data for PGZ-166).

    Accepts AI fields stored as ``{"value": ..., "check": ...}`` or as a bare value.
    """
    ai_fields = ai_fields or {}
    result = {}
    for name in [*ai_fields, *(n for n in saved if n not in ai_fields)]:
        ai = ai_fields.get(name)
        if isinstance(ai, dict) and "value" in ai:
            value, check = ai.get("value"), ai.get("check")
        else:
            value, check = ai, None
        result[name] = {"value": value, "check": check, "final": saved.get(name)}
    return result


def _prefill_expiry(analysis: DocumentAnalysis) -> datetime | None:
    """Return ``prefill["expiry_date"]`` (ISO date or datetime) as a UTC datetime, or ``None``."""
    raw = (analysis.prefill or {}).get("expiry_date")
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        logger.warning("Analysis %s has an invalid prefill expiry date", analysis.id)
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


@dataclass(frozen=True)
class AnalysisContext:
    """What the analysis use case needs besides the analysis repository: provider, quality gate and lookups."""

    extractor: DocumentExtractor
    quality_gate: QualityGate
    load_entity: Callable[[AnalysisEntityType, str], Any]
    insurer_catalog: Callable[[], list[tuple[int, str]]]


def entity_loader(car_repository: Any, driver_repository: Any, guarantor_repository: Any) -> Callable[..., Any]:
    """Return a lookup of the existing car, driver, guarantor or associate of an analysis context."""

    def load(entity_type: AnalysisEntityType, entity_id: str) -> Any:
        if entity_type is AnalysisEntityType.CAR:
            return car_repository.get_by_id(entity_id)
        if entity_type is AnalysisEntityType.DRIVER:
            return driver_repository.get_by_id(entity_id)
        if not (entity_id.isascii() and entity_id.isdigit()):
            return None
        if entity_type is AnalysisEntityType.GUARANTOR:
            return guarantor_repository.get_by_id(int(entity_id))
        return car_repository.get_associate_by_id(int(entity_id))

    return load


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _analyzed_at(analysis: DocumentAnalysis) -> datetime:
    return _as_utc(analysis.analyzed_at) if analysis.analyzed_at else datetime.min.replace(tzinfo=UTC)


def _store_usage(analysis: DocumentAnalysis, run: ExtractionRun, model_version: str | None) -> None:
    """Add the usage of *run* to the totals of every run and append its provider calls; duration is the last run's."""
    analysis.model_version = model_version or analysis.model_version
    analysis.input_tokens = (analysis.input_tokens or 0) + run.input_tokens
    analysis.output_tokens = (analysis.output_tokens or 0) + run.output_tokens
    analysis.estimated_cost = round(float(analysis.estimated_cost or 0) + run.estimated_cost, 6)
    analysis.duration_ms = run.duration_ms
    analysis.provider_calls = [
        *(analysis.provider_calls or []),
        *({"run": analysis.attempts, **call} for call in run.calls),
    ]
    analysis.analyzed_at = datetime.now(UTC)


def _cross_checked_keys(declared_type: str) -> list[str]:
    keys: set[str] = set()
    for check in (get_doc_type_spec(declared_type) or {}).get("validation", {}).get("cross_checks", []):
        entity_keys = check.get("entity") or []
        keys.update([entity_keys] if isinstance(entity_keys, str) else entity_keys)
    return sorted(keys)


def context_fingerprint(
    data: AnalyzeRequestSchema,
    entity: dict[str, Any] | None,
    used_analysis_ids: list[str],
) -> dict[str, Any]:
    """Return what a level-2 result depends on besides the document.

    The form, the related analyses that were used and the entity values compared by the cross-checks of the type.
    """
    values = (
        {key: None if entity.get(key) is None else str(entity[key]) for key in _cross_checked_keys(data.declared_type)}
        if entity is not None
        else {}
    )
    return {
        "entity_type": data.entity_type.value,
        "entity_id": data.entity_id,
        "related_analysis_ids": sorted(used_analysis_ids),
        "entity_values": values,
    }


def _revalidatable(analysis: DocumentAnalysis) -> bool:
    """Whether a stored result only depends on its context (never the document), so another context validates it again."""
    if (analysis.result or {}).get("level1") is None:
        return False
    if analysis.status == AnalysisStatus.ANALYZED.value:
        return True
    return analysis.status == AnalysisStatus.REJECTED.value and analysis.reason == RejectionReason.CROSS_CHECK_CONFLICT


def _stale_without_runs(analysis: DocumentAnalysis, stale_before: datetime) -> bool:
    """Whether a run died holding the last claim: a stale ``analyzing`` row with no runs left counts as ``failed``."""
    started = analysis.analysis_started_at
    return (
        analysis.status == AnalysisStatus.ANALYZING.value
        and (started is None or _as_utc(started) < stale_before)
        and (analysis.attempts or 0) >= AI.MAX_ANALYSIS_RUNS
    )


def _stored_extraction(analysis: DocumentAnalysis) -> ExtractionResult:
    """Rebuild the parts of the extraction that level 2 reads (type, expiry source, unreadable fields)."""
    result = analysis.result
    return ExtractionResult(
        detected_type=analysis.detected_type,
        issuing_state=None,
        expiry_source=ExpirySource(result.get("expiry_source", ExpirySource.NONE.value)),
        fields={},
        unreadable_fields=list(result.get("unreadable_fields", [])),
        model_version=analysis.model_version or "",
        input_tokens=0,
        output_tokens=0,
        estimated_cost=0.0,
        duration_ms=0,
        pages_sent=0,
    )


@dataclass
class ClaimedAnalysis:
    """An analysis claimed by this request, with what its run needs and the status to give back if it does not run."""

    analysis_id: uuid.UUID
    previous_status: str
    claimed_at: datetime
    stale_before: datetime
    entity: dict[str, Any] | None
    siblings: dict[str, Level1Result]
    context: dict[str, Any]
    analysis: DocumentAnalysis | None = None
    files: list[ExtractionFile] = field(default_factory=list)
    outcome: AnalysisOutcome | None = None


class AnalysisLog:
    """One structured log line per analysis request; never extracted values, file contents or URLs."""

    def __init__(self, data: AnalyzeRequestSchema):
        self.entry: dict[str, Any] = {
            "analysis_id": str(data.analysis_id),
            "declared_type": data.declared_type,
            "entity_type": data.entity_type.value,
            "steps_ms": {},
            "attempts": 0,
        }
        self.attempts = 0
        self.alert: str | None = None

    def step(self, name: str, started: float) -> None:
        """Record the duration of one step."""
        self.entry["steps_ms"][name] = int((time.monotonic() - started) * 1000)

    def provider_error(self, error: Exception, error_class: Any, alert: str | None) -> None:
        """Record the provider error identifiers (never document data)."""
        self.entry["error_class"] = str(error_class)
        self.entry["provider_code"] = getattr(error, "status_code", None)
        self.entry["provider_status"] = getattr(error, "provider_status", None)
        self.entry["provider_reason"] = getattr(error, "provider_reason", None)
        self.alert = alert

    def emit(self, started: float, outcome: str, status_code: int) -> None:
        """Write the log line."""
        self.entry["attempts"] = self.attempts
        self.entry["outcome"] = outcome
        self.entry["status_code"] = status_code
        self.entry["duration_ms"] = int((time.monotonic() - started) * 1000)
        if self.alert:
            self.entry["alert"] = self.alert
            logger.error("document_analysis %s", json.dumps(self.entry))
        elif self.entry.get("error_class") == "content_blocked":
            logger.warning("document_analysis %s", json.dumps(self.entry))
        else:
            logger.info("document_analysis %s", json.dumps(self.entry))


def _can_be_entered_manually(analysis: DocumentAnalysis) -> bool:
    if analysis.status == AnalysisStatus.FAILED.value:
        return True
    if _stale_without_runs(analysis, datetime.now(UTC) - timedelta(seconds=AnalysisConfig.CLAIM_STALE_SECONDS)):
        return True
    return analysis.status == AnalysisStatus.REJECTED.value and analysis.reason not in NO_MANUAL_ENTRY_REASONS


class DocumentAnalysisService:
    """Service for temporary document analyses."""

    def __init__(
        self,
        repository: DocumentAnalysisRepository,
        document_repository: DocumentRepository,
        context: AnalysisContext | None = None,
    ):
        """Initialize the service; repositories must share the request session (one transaction)."""
        self.repository = repository
        self.document_repository = document_repository
        self.context = context

    async def analyze(self, data: AnalyzeRequestSchema, caller: AuthUser) -> AnalysisOutcome:
        """Analyze an uploaded document within the request and return the status and body of the response.

        A stored result is returned without calling the provider again; ``manual_entry_allowed`` is computed for
        the caller on every response. Database and storage work runs in worker threads; the database connection
        is given back to the pool while the provider is called.
        """
        started = time.monotonic()
        log = AnalysisLog(data)
        claimed = await anyio.to_thread.run_sync(self._start, data, caller, log, started)
        if isinstance(claimed, AnalysisOutcome):
            return claimed
        run = None
        if claimed.outcome is None:
            step = time.monotonic()
            try:
                run = await extract_with_retries(
                    self.context.extractor,
                    claimed.files,
                    data.declared_type,
                    analysis_id=str(claimed.analysis_id),
                )
            except Exception as ex:
                await anyio.to_thread.run_sync(self._abort, claimed, log, started, ex, True)
                raise
            log.step("extraction", step)
            log.attempts = run.attempts
        return await anyio.to_thread.run_sync(self._complete, claimed, run, data, caller, log, started)

    def _start(
        self,
        data: AnalyzeRequestSchema,
        caller: AuthUser,
        log: "AnalysisLog",
        started: float,
    ) -> "AnalysisOutcome | ClaimedAnalysis":
        """Return a stored or re-evaluated outcome, or claim the analysis and read its files for the provider."""
        analysis = self.repository.get(data.analysis_id)
        if analysis is None or analysis.created_by != caller.username:
            raise AnalysisNotFoundException(data.analysis_id)
        self._check_request(analysis, data)

        if _revalidatable(analysis):
            entity = self._entity(data)
            siblings, used = self._siblings(data, caller)
            context = context_fingerprint(data, entity, used)
            if analysis.result.get("context") != context:
                return self._reevaluate(analysis, data, caller, log, started, entity, siblings, context)

        now = datetime.now(UTC)
        stale_before = now - timedelta(seconds=AnalysisConfig.CLAIM_STALE_SECONDS)
        settled = self._settled(analysis, stale_before, caller, log, started)
        if settled is not None:
            return settled

        step = time.monotonic()
        self._check_files(analysis)
        entity = self._entity(data)
        siblings, used = self._siblings(data, caller)
        context = context_fingerprint(data, entity, used)
        log.step("preconditions", step)

        previous_status = analysis.status
        if not self.repository.claim(data.analysis_id, now, stale_before, AI.MAX_ANALYSIS_RUNS, previous_status):
            current = self.repository.get(data.analysis_id)
            settled = self._settled(current, stale_before, caller, log, started) if current is not None else None
            if settled is not None:
                return settled
            raise AnalysisInProgressException(data.analysis_id)

        claimed = ClaimedAnalysis(
            data.analysis_id,
            AnalysisStatus.FAILED.value if previous_status == AnalysisStatus.FAILED.value else AnalysisStatus.UPLOADED.value,
            now,
            stale_before,
            entity,
            siblings,
            context,
        )
        try:
            claimed.analysis = self._claimed_analysis(data.analysis_id)
            claimed.files, claimed.outcome = self._read_files(claimed.analysis, data, log)
            if claimed.outcome is None:
                self._refresh_claim(claimed)
        except Exception as ex:
            self._abort(claimed, log, started, ex, False)
            raise
        self.repository.release_connection()
        return claimed

    def _claimed_analysis(self, analysis_id: uuid.UUID) -> DocumentAnalysis:
        analysis = self.repository.get(analysis_id)
        if analysis is None:
            raise AnalysisNotFoundException(analysis_id)
        return analysis

    def _refresh_claim(self, claimed: "ClaimedAnalysis") -> None:
        """Restart the claim time right before the provider call; a lost claim raises in progress."""
        refreshed_at = datetime.now(UTC)
        try:
            owned = self.repository.refresh_claim(claimed.analysis, claimed.claimed_at, refreshed_at)
        except Exception:
            self.repository.release(claimed.analysis_id, refreshed_at, claimed.previous_status, refund=True)
            raise
        if not owned:
            raise AnalysisInProgressException(claimed.analysis_id)
        claimed.claimed_at = refreshed_at

    def _complete(
        self,
        claimed: "ClaimedAnalysis",
        run: ExtractionRun | None,
        data: AnalyzeRequestSchema,
        caller: AuthUser,
        log: "AnalysisLog",
        started: float,
    ) -> AnalysisOutcome:
        """Validate and store the outcome of the run while it still owns its claim."""
        analysis = claimed.analysis
        try:
            outcome = claimed.outcome or self._outcome(analysis, run, data, claimed, log)
            step = time.monotonic()
            stored = self.repository.finish(analysis, claimed.claimed_at)
            log.step("persist", step)
        except Exception as ex:
            self._abort(claimed, log, started, ex, run is not None and run.attempts > 0)
            raise
        if not stored:
            logger.warning("Analysis %s lost its claim while running; the newer state is kept", analysis.id)
            current = self.repository.get(analysis.id)
            stale_before = claimed.stale_before
            settled = self._settled(current, stale_before, caller, log, started) if current is not None else None
            if settled is not None:
                return settled
            raise AnalysisInProgressException(analysis.id)
        log.emit(started, analysis.status, outcome.status_code)
        return respond(outcome, caller.role, analysis.status, analysis.reason)

    def _abort(
        self,
        claimed: "ClaimedAnalysis",
        log: "AnalysisLog",
        started: float,
        error: Exception,
        provider_called: bool,
    ) -> None:
        """Give the claim back after an error: refunded when the provider was not called, else ``failed`` and charged."""
        if provider_called:
            self.repository.release(claimed.analysis_id, claimed.claimed_at, AnalysisStatus.FAILED.value, refund=False)
        else:
            self.repository.release(claimed.analysis_id, claimed.claimed_at, claimed.previous_status, refund=True)
        log.emit(started, "error", getattr(error, "status_code", 500))

    def _reevaluate(
        self,
        analysis: DocumentAnalysis,
        data: AnalyzeRequestSchema,
        caller: AuthUser,
        log: "AnalysisLog",
        started: float,
        entity: dict[str, Any] | None,
        siblings: dict[str, Level1Result],
        context: dict[str, Any],
    ) -> AnalysisOutcome:
        """Validate the stored level 1 again with the context of this request, without calling the provider."""
        expected_status = analysis.status
        level1 = Level1Result.from_dict(analysis.result["level1"])
        extraction = _stored_extraction(analysis)
        outcome = self._apply_validation(analysis, data, level1, extraction, entity, siblings, context)
        if not self.repository.store_reevaluation(analysis, expected_status):
            current = self.repository.get(analysis.id)
            if current is None:
                raise AnalysisNotFoundException(data.analysis_id)
            if current.status == AnalysisStatus.CONSUMED.value:
                raise AnalysisConsumedException(analysis.id)
            raise AnalysisInProgressException(analysis.id)
        log.emit(started, "reevaluated", outcome.status_code)
        return respond(outcome, caller.role, analysis.status, analysis.reason)

    @staticmethod
    def _settled(
        analysis: DocumentAnalysis,
        stale_before: datetime,
        caller: AuthUser,
        log: "AnalysisLog",
        started: float,
    ) -> AnalysisOutcome | None:
        """Return the answer of an analysis that must not run now (stored, capped), raise if it cannot, else ``None``."""
        if analysis.status == AnalysisStatus.CONSUMED.value:
            raise AnalysisConsumedException(analysis.id)
        if analysis.status in {AnalysisStatus.ANALYZED.value, AnalysisStatus.REJECTED.value} and analysis.result:
            outcome = AnalysisOutcome(analysis.result["status_code"], analysis.result["body"])
            log.emit(started, "stored", outcome.status_code)
            return respond(outcome, caller.role, analysis.status, analysis.reason)
        if analysis.status == AnalysisStatus.ANALYZING.value and (
            analysis.analysis_started_at is not None and _as_utc(analysis.analysis_started_at) >= stale_before
        ):
            raise AnalysisInProgressException(analysis.id)
        if (analysis.attempts or 0) >= AI.MAX_ANALYSIS_RUNS:
            outcome = AnalysisOutcome(
                409,
                unavailable_body(
                    AnalysisErrorCode.ANALYSIS_ATTEMPTS_EXCEEDED,
                    "The document could not be analyzed after several tries; upload it again",
                ),
            )
            log.emit(started, "attempts_exceeded", outcome.status_code)
            status = AnalysisStatus.FAILED.value if _stale_without_runs(analysis, stale_before) else analysis.status
            return respond(outcome, caller.role, status, analysis.reason)
        return None

    @staticmethod
    def _check_request(analysis: DocumentAnalysis, data: AnalyzeRequestSchema) -> None:
        if data.declared_type != analysis.declared_type:
            raise DeclaredTypeMismatchException(data.declared_type, analysis.declared_type)
        if not is_ai_analyzable(data.declared_type) or not (get_doc_type_spec(data.declared_type) or {}).get("fields"):
            raise DocumentTypeNotAnalyzableException(data.declared_type)
        if not is_valid_for_entity(data.declared_type, data.entity_type.value):
            raise DocumentTypeNotAllowedException(data.declared_type, f"a {data.entity_type.value}")

    @staticmethod
    def _check_files(analysis: DocumentAnalysis) -> None:
        for index, file in enumerate(analysis.files):
            stored = r2.head_document(file["key"])
            if stored is None:
                raise AnalysisFileMissingException(analysis.id, index)
            if stored.content_type != file["content_type"] or stored.size != file["size"]:
                raise AnalysisFileInvalidException(analysis.id, index)

    def _entity(self, data: AnalyzeRequestSchema) -> dict[str, Any] | None:
        if data.entity_id is None:
            return None
        entity = self.context.load_entity(data.entity_type, data.entity_id)
        if entity is None:
            raise EntityNotFoundException(data.entity_type.value, data.entity_id)
        return {column.key: getattr(entity, column.key) for column in sa_inspect(entity).mapper.column_attrs}

    def _siblings(self, data: AnalyzeRequestSchema, caller: AuthUser) -> tuple[dict[str, Level1Result], list[str]]:
        """Return the level 1 of the newest usable related analysis of each type and the ids of those used."""
        ids = [i for i in dict.fromkeys(data.related_analysis_ids) if i != data.analysis_id]
        usable = [
            a
            for a in self.repository.get_many(ids)
            if a.created_by == caller.username
            and a.status == AnalysisStatus.ANALYZED.value
            and (a.result or {}).get("level1") is not None
        ]
        ignored = len(ids) - len(usable)
        if ignored:
            logger.info("Analysis %s ignored %d related analyses", data.analysis_id, ignored)
        chosen: dict[str, DocumentAnalysis] = {}
        for related in usable:
            if related.declared_type in chosen:
                logger.info("Analysis %s has several related %s analyses", data.analysis_id, related.declared_type)
                if _analyzed_at(related) <= _analyzed_at(chosen[related.declared_type]):
                    continue
            chosen[related.declared_type] = related
        siblings = {doc_type: Level1Result.from_dict(a.result["level1"]) for doc_type, a in chosen.items()}
        return siblings, [str(a.id) for a in chosen.values()]

    def _read_files(
        self,
        analysis: DocumentAnalysis,
        data: AnalyzeRequestSchema,
        log: "AnalysisLog",
    ) -> tuple[list[ExtractionFile], AnalysisOutcome | None]:
        """Download the files and run the quality gate; return them, or the stored rejection of a bad image."""
        step = time.monotonic()
        files = []
        stored_files = []
        for index, file in enumerate(analysis.files):
            try:
                downloaded = r2.download_document(file["key"])
            except ClientError as ex:
                if r2.is_not_found(ex):
                    raise AnalysisFileMissingException(analysis.id, index) from ex
                raise
            files.append(ExtractionFile(downloaded.data, file["content_type"]))
            stored_files.append({**file, "etag": downloaded.etag})
        analysis.files = stored_files
        log.step("download", step)

        step = time.monotonic()
        checked = []
        for file in files:
            quality = self.context.quality_gate.check(file.data, file.mime_type, data.declared_type)
            if quality.reasons:
                log.step("quality", step)
                return [], self._store_rejection(analysis, quality.reasons[0], [], None)
            checked.append(ExtractionFile(quality.data, file.mime_type))
        log.step("quality", step)
        return checked, None

    def _outcome(
        self,
        analysis: DocumentAnalysis,
        run: ExtractionRun,
        data: AnalyzeRequestSchema,
        claimed: "ClaimedAnalysis",
        log: "AnalysisLog",
    ) -> AnalysisOutcome:
        """Store the failure of *run*, or validate its result for the form."""
        if run.error is not None:
            return self._store_failure(analysis, run, log)
        step = time.monotonic()
        result = run.result
        level1 = validate_level1(result, data.declared_type)
        analysis.detected_type = result.detected_type
        _store_usage(analysis, run, result.model_version)
        outcome = self._apply_validation(
            analysis,
            data,
            level1,
            result,
            claimed.entity,
            claimed.siblings,
            claimed.context,
        )
        log.step("validation", step)
        return outcome

    def _apply_validation(
        self,
        analysis: DocumentAnalysis,
        data: AnalyzeRequestSchema,
        level1: Level1Result,
        extraction: ExtractionResult,
        entity: dict[str, Any] | None,
        siblings: dict[str, Level1Result],
        context: dict[str, Any],
    ) -> AnalysisOutcome:
        """Run level 2 for the context of *data* and store its outcome, level 1 and the context in the analysis."""
        validation = validate_level2(
            level1,
            extraction,
            data.declared_type,
            entity_type=data.entity_type.value,
            siblings=siblings,
            entity=entity,
            insurer_catalog=self.context.insurer_catalog(),
        )
        analysis.extracted_fields = validation.to_dict()["fields"]
        stored = {
            "unreadable_fields": extraction.unreadable_fields,
            "expiry_source": extraction.expiry_source.value,
            "level1": level1.to_dict(),
            "context": context,
        }
        if validation.acceptable:
            analysis.status = AnalysisStatus.ANALYZED.value
            analysis.reason = None
            analysis.prefill = {**validation.prefill, "expiry_date": validation.expiry_date}
            outcome = AnalysisOutcome(
                200,
                success_body(str(analysis.id), data.declared_type, analysis.detected_type, validation),
            )
        else:
            analysis.status = AnalysisStatus.REJECTED.value
            analysis.reason = validation.rejection_reason.value
            analysis.prefill = None
            outcome = AnalysisOutcome(422, rejected_body(analysis.reason, validation.rejected_fields))
        analysis.result = {"status_code": outcome.status_code, "body": outcome.body, **stored}
        return outcome

    def _store_rejection(
        self,
        analysis: DocumentAnalysis,
        reason: str,
        fields: list[str],
        detail: str | None,
    ) -> AnalysisOutcome:
        outcome = AnalysisOutcome(422, rejected_body(reason, fields, detail))
        analysis.status = AnalysisStatus.REJECTED.value
        analysis.reason = reason
        analysis.prefill = None
        analysis.analyzed_at = datetime.now(UTC)
        analysis.result = {"status_code": outcome.status_code, "body": outcome.body}
        return outcome

    def _store_failure(self, analysis: DocumentAnalysis, run: ExtractionRun, log: "AnalysisLog") -> AnalysisOutcome:
        error = run.error
        error_class = classify_provider_error(error)
        response = FAILURE_RESPONSES[error_class]
        log.provider_error(error, error_class, response.alert)
        _store_usage(analysis, run, None)
        if response.analysis_status is AnalysisStatus.REJECTED:
            return self._store_rejection(analysis, response.reason.value, [], response.detail)
        if run.attempts == 0 or error_class in NOT_CHARGED_ERROR_CLASSES:
            analysis.attempts = max((analysis.attempts or 1) - 1, 0)
        outcome = AnalysisOutcome(response.status_code, unavailable_body(failure_code(response), response.detail))
        analysis.status = AnalysisStatus.FAILED.value
        analysis.reason = response.reason.value
        analysis.prefill = None
        analysis.result = {"status_code": outcome.status_code, "body": outcome.body}
        return outcome

    def request_upload_urls(
        self,
        data: AnalysisUploadUrlRequestSchema,
        caller: AuthUser,
    ) -> AnalysisUploadUrlResponseSchema:
        """Validate the declared files, create the analysis and return one presigned PUT URL per file."""
        if data.declared_type not in REGISTRATION_DOCUMENT_TYPES:
            raise DocumentTypeNotAllowedException(data.declared_type)

        max_files = get_max_files(data.declared_type)
        if len(data.files) > max_files:
            raise TooManyFilesException(data.declared_type, max_files)

        for index, file in enumerate(data.files):
            if file.content_type not in ALLOWED_CONTENT_TYPES:
                raise InvalidContentTypeException(file.content_type)
            check_declared_size(file.size, UPLOADS.MAX_DOCUMENT_BYTES, index)

        analysis_id = uuid.uuid4()
        files = [
            {"key": temp_key(analysis_id, index, file.content_type), "content_type": file.content_type, "size": file.size}
            for index, file in enumerate(data.files)
        ]
        expires_in = DocumentConfig.PRESIGNED_URL_EXPIRES_SECONDS
        uploads = [
            AnalysisUploadSchema(
                key=f"private/{file['key']}",
                url=r2.generate_document_upload_url(
                    file["key"],
                    file["content_type"],
                    expires_in=expires_in,
                    content_length=file["size"],
                ),
            )
            for file in files
        ]

        self.repository.create(
            DocumentAnalysis(
                id=analysis_id,
                declared_type=data.declared_type,
                files=files,
                status=AnalysisStatus.UPLOADED.value,
                created_by=caller.username,
            ),
        )
        logger.info(
            "Document analysis %s created: type=%s files=%d by=%s",
            analysis_id,
            data.declared_type,
            len(files),
            caller.username,
        )
        return AnalysisUploadUrlResponseSchema(analysis_id=analysis_id, uploads=uploads, expires_in=expires_in)

    def lock_section_analyses(self, analysis_ids: list[uuid.UUID]) -> dict[uuid.UUID, DocumentAnalysis]:
        """Row-lock the analyses of a section until the caller's transaction ends; never commits."""
        return self.repository.get_many_for_update(analysis_ids)

    def lock_validated_section_analyses(
        self,
        *,
        entity_type: DocumentEntityType,
        analysis_ids: list[uuid.UUID],
        manual_analysis_ids: list[uuid.UUID],
        allowed_types: set[str],
        caller: AuthUser,
    ) -> dict[uuid.UUID, DocumentAnalysis]:
        """Row-lock the analyses of a section and check each one as the promotion will; never commits."""
        manual_ids = set(manual_analysis_ids)
        if manual_ids and caller.role != Role.OWNER:
            raise ManualEntryRequiresOwnerException
        requested = [*analysis_ids, *manual_analysis_ids]
        seen: set[uuid.UUID] = set()
        for analysis_id in requested:
            if analysis_id in seen:
                raise AnalysisDuplicatedException(analysis_id)
            seen.add(analysis_id)
        analyses = self.repository.get_many_for_update(requested)
        for analysis_id in requested:
            self._validate_for_promotion(
                analyses.get(analysis_id),
                analysis_id,
                entity_type,
                allowed_types,
                caller,
                manual=analysis_id in manual_ids,
            )
        return analyses

    def section_fields_requiring_owner(
        self,
        entity_type: DocumentEntityType,
        submitted: Mapping[str, Any],
        analyses: Iterable[DocumentAnalysis],
        caller: AuthUser,
        stored: object,
        linked_types: Iterable[str],
    ) -> list[str]:
        """Return the submitted document-sourced fields that only an owner may send when saving a section of *stored*."""
        if caller.role == Role.OWNER:
            return []
        return section_fields_requiring_owner(
            caller.role,
            entity_type.value,
            submitted,
            _caller_results(analyses, caller),
            stored,
            linked_types,
            self.context.insurer_catalog(),
        )

    def fields_requiring_owner(
        self,
        entity_type: DocumentEntityType,
        submitted: Mapping[str, Any],
        analyses: Iterable[DocumentAnalysis],
        caller: AuthUser,
    ) -> list[str]:
        """Return the submitted document-sourced fields that only an owner may send, checked against the stored results."""
        if caller.role == Role.OWNER:
            return []
        return registration_fields_requiring_owner(
            caller.role,
            entity_type.value,
            submitted,
            _caller_results(analyses, caller),
            self.context.insurer_catalog(),
        )

    def promote_analyses(
        self,
        *,
        entity_type: DocumentEntityType,
        entity_id: str,
        analysis_ids: list[uuid.UUID],
        manual_analysis_ids: list[uuid.UUID],
        allowed_types: set[str],
        final_values: dict[uuid.UUID, FinalValues],
        caller: AuthUser,
    ) -> PromotionResult:
        """Turn confirmed analyses into final documents of an entity inside the caller's transaction; never commits."""
        manual_ids = set(manual_analysis_ids)
        if manual_ids and caller.role != Role.OWNER:
            raise ManualEntryRequiresOwnerException

        requested = [*analysis_ids, *manual_analysis_ids]
        seen: set[uuid.UUID] = set()
        for analysis_id in requested:
            if analysis_id in seen:
                raise AnalysisDuplicatedException(analysis_id)
            seen.add(analysis_id)

        analyses = self.repository.get_many_for_update(requested)
        selected = [
            self._validate_for_promotion(analyses.get(i), i, entity_type, allowed_types, caller, manual=i in manual_ids)
            for i in requested
        ]

        for analysis in selected:
            requires_etag = analysis.id not in manual_ids and is_ai_analyzable(analysis.declared_type)
            for index, file in enumerate(analysis.files):
                stored = r2.head_document(file["key"])
                if stored is None:
                    raise AnalysisFileMissingException(analysis.id, index)
                expected = file.get("etag")
                if (requires_etag and not expected) or (expected and stored.etag != expected):
                    raise AnalysisFileChangedException(analysis.id, index)
                if stored.size != file["size"] or stored.content_type != file["content_type"]:
                    raise UploadedFileMismatchException

        result = PromotionResult()
        try:
            planned: list[tuple[DocumentAnalysis, dict, str]] = []
            for analysis in selected:
                for index, file in enumerate(analysis.files):
                    final_key = f"{entity_type.value}/{entity_id}/{uuid.uuid4()}.{extension_for(file['content_type'])}"
                    try:
                        r2.copy_document(file["key"], final_key, if_match=file.get("etag"))
                    except ClientError as ex:
                        if r2.is_precondition_failed(ex):
                            raise AnalysisFileChangedException(analysis.id, index) from ex
                        raise
                    result.final_keys.append(final_key)
                    planned.append((analysis, file, final_key))

            now = datetime.now(UTC)
            for analysis, file, final_key in planned:
                document = self._build_document(
                    analysis,
                    final_key,
                    final_values.get(analysis.id) or FinalValues(),
                    caller,
                    now,
                    manual=analysis.id in manual_ids,
                )
                self.document_repository.create(document, commit=False)
                self._link(document.id, entity_type, entity_id)
                result.documents.append(document)
                result.temp_keys.append(file["key"])

            for analysis in selected:
                self.repository.mark_consumed(analysis, now)
        except Exception:
            rollback_promotion(result)
            raise

        logger.info(
            "Promoted %d analyses (%d manual) to %d documents of %s %s by %s",
            len(selected),
            len(manual_ids),
            len(result.documents),
            entity_type.value,
            entity_id,
            caller.username,
        )
        return result

    @staticmethod
    def _validate_for_promotion(
        analysis: DocumentAnalysis | None,
        analysis_id: uuid.UUID,
        entity_type: DocumentEntityType,
        allowed_types: set[str],
        caller: AuthUser,
        *,
        manual: bool,
    ) -> DocumentAnalysis:
        if analysis is None or analysis.created_by != caller.username:
            raise AnalysisNotFoundException(analysis_id)
        if analysis.status == AnalysisStatus.CONSUMED.value:
            raise AnalysisConsumedException(analysis_id)
        if analysis.declared_type not in allowed_types or not is_valid_for_entity(
            analysis.declared_type,
            entity_type.value,
        ):
            raise DocumentTypeNotAllowedException(analysis.declared_type, f"this {entity_type.value} section")
        if manual:
            if not _can_be_entered_manually(analysis):
                raise ManualEntryNotAllowedException(analysis_id)
        elif is_ai_analyzable(analysis.declared_type):
            if analysis.status != AnalysisStatus.ANALYZED.value:
                raise AnalysisNotAnalyzedException(analysis_id, analysis.status)
        elif analysis.status != AnalysisStatus.UPLOADED.value:
            raise AnalysisNotAnalyzedException(analysis_id, analysis.status)
        return analysis

    @staticmethod
    def _build_document(
        analysis: DocumentAnalysis,
        final_key: str,
        final: FinalValues,
        caller: AuthUser,
        now: datetime,
        *,
        manual: bool,
    ) -> Document:
        """Build the final document of one file, with the status and verification of its kind of promotion."""
        document = Document(
            type=analysis.declared_type,
            url=final_key,
            category=DocumentCategory.UNCLASSIFIED.value,
            analysis_id=analysis.id,
            detected_type=analysis.detected_type,
            model_version=analysis.model_version,
            analyzed_at=analysis.analyzed_at,
            attempts=0,
        )
        if manual:
            document.status = DocumentAnalysisStatus.NOT_ANALYZED.value
            document.extracted_fields = None
            document.expiry_date = final.expiry_date
            document.verified_by = caller.username
            document.verified_at = now
        elif is_ai_analyzable(analysis.declared_type):
            document.status = DocumentAnalysisStatus.VALID.value
            document.extracted_fields = _evaluation_fields(analysis.extracted_fields, final.fields)
            document.expiry_date = final.expiry_date or _prefill_expiry(analysis)
            document.verified_by = caller.username
            document.verified_at = now
        else:
            document.status = DocumentAnalysisStatus.NOT_ANALYZED.value
            document.extracted_fields = None
            document.expiry_date = final.expiry_date
        return document

    def _link(self, document_id: int, entity_type: DocumentEntityType, entity_id: str) -> None:
        if entity_type == DocumentEntityType.CAR:
            self.document_repository.link_to_car(document_id, entity_id, commit=False)
        elif entity_type == DocumentEntityType.DRIVER:
            self.document_repository.link_to_driver(document_id, entity_id, commit=False)
        elif entity_type == DocumentEntityType.GUARANTOR:
            self.document_repository.link_to_guarantor(document_id, int(entity_id), commit=False)
        elif entity_type == DocumentEntityType.GARAGE:
            self.document_repository.link_to_garage(document_id, int(entity_id), commit=False)
