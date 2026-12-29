# 🚚 Pegazzo Drivers Monolith API

This repository contains the **Pegazzo Monolith API**, built with **FastAPI** and **SQLAlchemy**, designed to manage drivers efficiently.

It includes full support for database migrations, testing, and local development.

---

## 📦 Tech Stack

- ⚡ **FastAPI** – high-performance async Python web framework
- 🧱 **SQLAlchemy** – ORM and database management
- 🐍 **Pipenv** – dependency and virtual environment management
- 🛠️ **Alembic** – database migrations
- ✅ **Pytest** – testing framework
- 🥬 **Celery + Redis** – async task queue for background jobs

---

## 🚀 Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/Kapibaras/pegazzo-monolith.git
cd pegazzo-monolith
```

### 2. Set up your development environment

This will create a virtual environment, install dependencies, and set up a pre-commit hook:

```bash
pipenv run setup
```

### 3. Configure environment variables

Create a `.env` file in the root directory:

```env
ENVIRONMENT=LOCAL
DEBUG=true
DATABASE_URL=sqlite:///./dev.db
```

> [!NOTE]
> 💡 You can also use a PostgreSQL instance:
>
> ```env
> DATABASE_URL=postgresql+psycopg2://user:password@localhost:5432/pegazzo
> ```

### 4. Run the application

```bash
pipenv run dev
```

> [!NOTE]
> By default, the API is available at on all your local network:
> 👉 [http://localhost:8000](http://localhost:8000)

### 5. Run tests

```bash
pipenv run test
```

### 6. (Optional) Open a Pipenv shell

```bash
pipenv shell
```

---

## 🔧 Database Migrations with Alembic

### Create a new migration

```bash
alembic revision --autogenerate -m "Description of change"
```

### Apply migrations

```bash
alembic upgrade head
```

### Revert the last migration

```bash
alembic downgrade -1
```

### View migration history

```bash
alembic history
```

### Show current migration

```bash
alembic current
```

---

## 🥬 Async Worker (Celery + Redis)

The monolith includes a Celery worker for async background tasks (document analysis, future expiry alerts, etc.).

### Architecture

```
FastAPI API  ──enqueue──>  Redis (broker)  ──deliver──>  Celery Worker
                                                           │
                                                     PostgreSQL (results)
                                                           │
                                                     Celery Beat (periodic checks)
```

- **Queue**: `documents` (default). Add more queues as needed in `app/worker/celery_app.py`.
- **Retries**: Provider errors (503, 429, timeouts) retry with backoff ~5/15/45/90s, total budget ~3 min. See `app/worker/retry.py`.
- **Time limits**: soft=4min, hard=5min per task.
- **Stuck task check**: Beat runs every 5 min — records in `processing` longer than `WORKER_STUCK_TASK_MINUTES` (default 10) are marked `failed`.
- **Idempotency**: Tasks skip records already in terminal state (at-least-once delivery safe).

### Running locally with Docker Compose

```bash
docker compose up
```

This starts: PostgreSQL, Redis, API (port 8000), Worker, and Beat.

### Running worker manually (without Docker)

```bash
# Start Redis (must be running)
# Terminal 1 — Worker
celery -A app.worker.celery_app worker --loglevel=INFO --concurrency=2 -Q documents

# Terminal 2 — Beat (periodic tasks)
celery -A app.worker.celery_app beat --loglevel=INFO
```

### Environment variables

| Variable | Description | Default (LOCAL) |
|---|---|---|
| `CELERY_BROKER_URL` | Redis broker URL | `redis://localhost:6379/0` |
| `CELERY_RESULT_BACKEND` | Redis result backend URL | `redis://localhost:6379/1` |
| `CELERY_TASK_ALWAYS_EAGER` | Run tasks synchronously (for tests) | `false` |
| `WORKER_STUCK_TASK_MINUTES` | Threshold for stuck task detection | `10` |

### Adding a new task

1. Create `app/worker/tasks/my_task.py`
2. Define the task using `@app.task` from `app.worker.celery_app`
3. For tasks with DB access, inherit from `BaseTask` (`app/worker/base.py`) and implement `process()`
4. The task is auto-discovered — no registration needed

### Health check

`GET /health` returns a `broker` field:
```json
{"status": "ok", "database": "ok", "broker": "ok"}
```
Broker down is **non-fatal** — the API keeps running, but the flag shows `unreachable`.

---

## 🤖 AI provider configuration

Document analysis calls Gemini **synchronously inside the API request** (no Celery). Settings live in the `AI` class of `app/config/variables.py` and are validated by `validate_ai_settings()` (`app/config/validation.py`), which runs in the FastAPI `lifespan`: the API refuses to boot if the key is missing outside `LOCAL` or the limits are inconsistent.

| Variable | Purpose | Default | Secret | Where it is configured |
|---|---|---|---|---|
| `GOOGLE_API_KEY` | Google AI Studio API key for Gemini | — (required outside `LOCAL`) | **Yes** | Local `.env` · Dokploy dev/staging/prod → **API service** |
| `GEMINI_MODEL` | Gemini model used for extraction | `gemini-3.8-flash` | No | Local `.env` · Dokploy → API service |
| `GEMINI_THINKING_LEVEL` | Thinking level sent on every extraction call (`low`, `medium`, `high`) | `low` | No | Local `.env` · Dokploy → API service |
| `GEMINI_TIMEOUT_SECONDS` | Timeout for a single provider call (at least 10: the provider rejects shorter deadlines) | `30` | No | Local `.env` · Dokploy → API service |
| `AI_RETRY_BUDGET_SECONDS` | Total time for every attempt of one analysis, waits included (must be `>= GEMINI_TIMEOUT_SECONDS`) | `55` | No | Local `.env` · Dokploy → API service |
| `AI_MAX_CONCURRENT_CALLS` | Provider calls running at the same time per process; waiting for a slot counts toward the budget | `4` | No | Local `.env` · Dokploy → API service |
| `AI_MAX_ANALYSIS_RUNS` | Runs of one analysis before `409 analysis_attempts_exceeded` | `3` | No | Local `.env` · Dokploy → API service |

> [!IMPORTANT]
> `GOOGLE_API_KEY` lives **only on the backend API service**. Do not add it to the Celery worker or beat, never log it, and never return it in `/health` or error responses.

`AI_RETRY_BUDGET_SECONDS` must stay below the stale claim time (`AnalysisConfig.CLAIM_STALE_SECONDS`, 120 s), so a slow run is never taken over by another request; the API refuses to boot otherwise. The claim time is restarted right before the provider call, so slow storage reads (retries, two files) do not count.

Timeout chain that must hold: `GEMINI_TIMEOUT_SECONDS` <= `AI_RETRY_BUDGET_SECONDS` < proxy timeout (Traefik/Dokploy and the dashboard server route, manual check in PGZ-167). With the defaults the worst case of one request is about 57 s; staging and production set these variables explicitly, so new defaults apply only after the Dokploy values change.

---

## 📏 Upload size limits

Files are uploaded by the browser directly to R2 with a presigned PUT; the API never receives the bytes. The limits are enforced on the server in two places: before signing (declared size) and when the upload is confirmed (stored object, read with `HEAD`).

| Variable | Purpose | Default | Where it is configured |
|---|---|---|---|
| `UPLOAD_MAX_DOCUMENT_BYTES` | Max size of a document (`pdf`, `jpeg`, `png`, `webp`): document uploads, analysis uploads and the extraction service | `15728640` (15 MB) | Local `.env` · Dokploy → API service |
| `UPLOAD_MAX_IMAGE_BYTES` | Max size of an image (`jpeg`, `png`, `webp`) | `10485760` (10 MB) | Local `.env` · Dokploy → API service |

Both must be whole numbers of bytes `> 0`. A value that is not an integer (for example `15MB`) stops the API and the worker on import with an error naming the variable; a value `<= 0` stops the API at startup. **Transition:** while `UPLOAD_MAX_DOCUMENT_BYTES` is not set, the API reads the former `AI_MAX_DOCUMENT_BYTES` and logs a warning at startup, so deploying does not change the effective limit. Rename the variable in Dokploy and remove the old one.

### Before signing

`POST /pegazzo/management/documents/upload-url`, `POST /pegazzo/management/images/upload-url` and `POST /pegazzo/management/documents/analysis/upload-url` require the exact `size` in bytes of each file (`422` when missing) and answer:

- `400 empty_file` for zero bytes;
- `400 file_too_large` over the limit, with the limit in `max_bytes`: `{ "detail": "...", "code": "file_too_large", "max_bytes": 15728640 }`.

The presigned PUT signs `Content-Type` and `Content-Length`, so the client must send exactly the declared size and type.

**Cloudflare R2 does not support presigned POST** (HTML form uploads with an S3 POST policy), so the `content-length-range` condition is not available: "`POST` (multipart form uploads via HTML forms) is not currently supported" ([R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)). The signed `Content-Length` of the PUT is the enforcement, and the check on confirmation is the second line.

### On confirmation

`POST /pegazzo/management/documents`, the image endpoints (`/images/cars/{id}/agency-image`, `/images/cars/{id}/photos`, `/images/drivers/{id}/photo`) and the image fields of `PATCH /management/cars/{id}` (`agencyImage`, `photos`) and `PATCH /management/drivers/{id}` (`photo`) check every file the entity does not reference yet (`app/services/uploads.py`):

1. The key or URL must be the one issued by the upload URL for **that entity**: `{entity_type}/{entity_id}/{uuid}.{ext}`, and images must be under our public bucket URL (`R2_PUBLIC_URL`). Anything else (another entity, a `tmp/analysis/` key, an external URL) → `400 invalid_upload_reference`.
2. A document key already used by another document → `409 document_key_in_use`. The unique constraint `uq_document_url` gives the same answer when two confirmations of one key race.
3. The object must exist (`400 uploaded_file_missing`), be non-empty (`empty_file`), within the limit (`file_too_large`) and have an allowed content type matching the extension of its key (`uploaded_file_mismatch`). On any of these the object is **deleted** before answering `400`. If the storage cannot be reached for this check → `503 storage_unavailable` (nothing is deleted or stored).

URLs the entity already has **in the same slot** are not checked again (for example images copied from another car); an image moved to another slot (agency image ↔ photos) is checked like a new one. On `PATCH` car and driver the check runs after the other validations, so a request rejected for another reason never touches the bucket. Existing objects are not checked retroactively.

The promotion of an analysis (`promote_analyses`) compares the stored size and content type with the values declared at upload for every promoted file (analyzed, evidence-only and manual entry) → `400 uploaded_file_mismatch`; the temporary file is left to the 24 h cleanup, as for the other promotion errors.

---

## 📄 Document analysis: temporary storage and promotion

Registration documents are uploaded and analyzed **before** the car, driver or associate exists. They live in a temporary area until the person saves a section of the registration; only then do they become final `Document` rows.

### Lifecycle of an analysis (`document_analysis`)

```
uploaded ──analysis (PGZ-124)──> analyzing ──> analyzed | rejected | failed ──section saved──> consumed
failed ──analysis again (up to AI_MAX_ANALYSIS_RUNS runs)──> analyzing
uploaded ──section saved (evidence-only types, e.g. plates)──────────────────────────────> consumed
```

1. `POST /pegazzo/management/documents/analysis/upload-url` (`OWNER`, `ADMIN`) validates the declared type, the number of files, the content types and the sizes (`UPLOAD_MAX_DOCUMENT_BYTES`, see [Upload size limits](#-upload-size-limits)), creates the row with `status = uploaded` and returns one presigned PUT per file (`Content-Type` and `Content-Length` are signed, URLs expire after 1 hour).
2. The browser PUTs the files directly to R2; the analysis endpoint (PGZ-124) fills the result columns and stores the `etag` of each file it read (`download_document`) in its `files` entry. The promotion only copies that exact version (`CopySourceIfMatch`); a file uploaded again after the analysis is rejected with `analysis_file_changed`.
3. A section endpoint calls `promote_analyses`: the files are copied to their final keys, one `Document` is created per file (linked by `document.analysis_id`) and the analysis becomes `consumed`.
4. Not consumed analyses older than **24 h** are deleted with their temporary files by the hourly beat task `cleanup-expired-analyses`. The R2 lifecycle rule (`private/tmp/` expires after 1 day) is the safety net.

An `analysis_id` is only usable by the user who created it; another user gets `404 analysis_not_found`.

### Storage keys

| Kind | Key in the documents bucket |
|---|---|
| Temporary file | `private/tmp/analysis/{analysis_id}/{index}.{ext}` |
| Final document | `private/{entity_type}/{entity_id}/{uuid}.{ext}` |

`document.url` and `document_analysis.files[].key` store keys **without** the `private/` prefix; the R2 helpers add it.

### Error codes

Errors keep the `{ "detail": "..." }` shape and add a stable `code` the frontend can rely on: `document_type_not_allowed`, `too_many_files`, `unsupported_content_type`, `empty_file`, `file_too_large`, `analysis_not_found`, `analysis_consumed`, `analysis_not_analyzed`, `analysis_file_missing`, `analysis_file_changed`, `analysis_duplicated`, `manual_entry_requires_owner`, `manual_entry_not_allowed`, `uploaded_file_mismatch`. The analysis endpoint adds the codes listed in its section below.

### Calling the promotion from a section endpoint

`promote_analyses` **never commits**: it flushes in the caller's session so the section data and its documents are committed together. The section service commits, then deletes the temporary files; on any failure it rolls back and deletes the copied final files.

```python
from app.enum.crm import DocumentEntityType
from app.services.document_analysis import FinalValues, finalize_promotion, rollback_promotion

result = None
try:
    car = self.repository.save_identity(car_id, body, commit=False)  # non-committing section write
    result = self.analysis_service.promote_analyses(
        entity_type=DocumentEntityType.CAR,
        entity_id=car.id,
        analysis_ids=body.analysis_ids,
        manual_analysis_ids=body.manual_analysis_ids,  # OWNER only, failed / rejected analyses
        allowed_types={"circulation_card", "plates"},  # identity section (PGZ-183); the invoice goes in section B
        final_values={doc.analysis_id: FinalValues(fields=doc.fields, expiry_date=doc.expiry_date) for doc in body.documents},
        caller=user,
    )
    self.repository.commit()
except Exception:
    self.repository.rollback()
    if result is not None:
        rollback_promotion(result)  # removes the copied final files; temporary files stay for a retry
    raise
finalize_promotion(result)  # best effort: deletes the temporary files
```

Rules enforced by the promotion: analyzable types need `status = analyzed`; evidence-only types are promoted from `uploaded`; manual entry (`manual_analysis_ids`) requires `OWNER` and an analysis that is `failed`, or `rejected` for any reason except `wrong_document` and `cross_check_conflict`. Analyzed documents are saved as `valid` and verified by the caller; manual and evidence-only ones as `not_analyzed` (manual ones verified by the owner).

---

## 📨 Document analysis endpoint (PGZ-124)

`POST /pegazzo/management/documents/analysis` (`OWNER`, `ADMIN`; `EMPLOYEE` → `403`) analyzes an uploaded document **within the request** and returns the data that pre-fills the registration form.

```json
{ "analysis_id": "b7c1...", "declared_type": "ine", "entity_type": "driver", "entity_id": null, "related_analysis_ids": [] }
```

- `entity_type` (required: `car`, `driver`, `associate`, `guarantor`) is the form the document fills; the same INE maps to different fields for a driver and for an associate. The declared type must be allowed for it in the registry (`allowed_entity_types`).
- `entity_id` (optional): an existing entity whose saved data is cross-checked (later sections). Unknown → `404 entity_not_found`.
- `related_analysis_ids` (optional, at most 10): other analyses of the same registration, created by the caller and `analyzed`; their stored level-1 results are the level-2 `siblings`. Unknown, foreign, consumed, rejected or not analyzed ids are ignored (logged). For two analyses of the same type the most recent wins.

### Pipeline

1. Preconditions: the analysis exists and belongs to the caller, the declared type matches the upload and has extraction fields, the type is allowed for `entity_type`, and every file is in the temporary area with its declared content type and size (`head_document`).
2. State: `analyzed` / `rejected` → the stored response (same status and body) without calling the provider; `consumed` → `409`; `analyzing` → `409 analysis_in_progress` (a claim older than 2 min is stale and claimed again); `failed` after `AI_MAX_ANALYSIS_RUNS` runs → `409 analysis_attempts_exceeded`. A stale `analyzing` claim with no runs left (the process died on the last run) answers the same and counts as `failed`, so an owner can still type the data.
   A stored `analyzed` result, or a `cross_check_conflict` rejection, is **validated again without the provider** when its context changes: the `entity_type` and `entity_id`, the related analyses that were **used** (a related analysis still running, rejected or of another user is ignored, and counts once it becomes usable) and the values of the entity that the cross-checks of the type compare (so corrected entity data clears a `cross_check_conflict`). The context is stored in `result.context`; every other rejection is about the document itself and stays final.
3. Claim: an atomic conditional update, only while the status is still the one read (so a claim given back restores exactly it), sets `analyzing`, `analysis_started_at` and `attempts + 1` and **commits**, so no lock is held during the provider call and two requests never pay twice. It only claims while `attempts < AI_MAX_ANALYSIS_RUNS`; a CHECK constraint keeps `analysis_started_at` set while `analyzing`.
4. Download (`download_document`): the `etag` of each read is stored in `files[i].etag` (the promotion copies only that version).
5. Quality gate (`DocumentQualityGate`, see below): the first rejected file answers `422` with all its reasons and the model is not called; otherwise each file goes on as returned by the gate (a photo turned upright is sent as JPEG).
6. Extraction with `extract_with_retries`. The endpoint is `async`: steps 1–5 and 7–8 run in worker threads, the database connection goes back to the pool before the provider call, and the extraction is awaited on the event loop.
7. Level 1 + level 2 validation with the context; the insurer catalog comes from the insurance table.
8. Persist and respond. The outcome is stored only while this request still owns the claim (same `analysis_started_at`); otherwise the newer state is returned. An unexpected error gives the claim back: before the provider was called, the previous status (`uploaded` or `failed`) with the run refunded; after a provider call (or an error inside the extraction), `failed` with the run charged, so a repeated internal error can never pay the provider without limit. `manual_entry_allowed` is computed for the caller on every response, never stored.

### Retries and budget

The files are prepared (PDF pages selected) once per run. Each attempt waits at most `min(GEMINI_TIMEOUT_SECONDS, remaining budget)`; no attempt starts with less than 10 s left (the provider minimum deadline); at most 3 attempts; waits of 1 s and 2 s, or the provider `retry_after` when it fits. Only transient errors (including malformed output and a finish reason `OTHER` without output) are retried.

A run is charged (`attempts`) only when the provider was really called and the failure was not ours: a run that never reached the provider (storage, database, no free slot) or that failed for `quota_or_billing` / `configuration` gives its run back; the analysis stays `failed`, so an owner can still type the data.

**Circuit breaker** (`app/documents/extraction/breaker.py`): a `quota_or_billing` or `configuration` failure opens a breaker in Redis (`CELERY_BROKER_URL`, key `pegazzo:ai_provider:breaker`) for `ExtractionConfig.BREAKER_OPEN_SECONDS` (300 s). While it is open every process answers `503 ai_service_unavailable` without calling the provider and without charging a run; when the key expires the next call tries the provider again. If Redis cannot be reached the breaker stays closed (calls go on).

| Case | Wait for the user |
|---|---|
| First attempt succeeds | ~12 s |
| Fast `503`, then success | ~14 s |
| Slow `504` (~30 s), then success | ~43 s |
| Two slow `504`s → `503` | ~57 s (worst case) |

### Responses

| Status | When | Body |
|---|---|---|
| `200` | Acceptable document | `analysis_id`, `declared_type`, `detected_type`, `fields`, `prefill`, `warnings` (each with `form_fields`), `expiry_date` |
| `422` | Not acceptable (no prefill) | `detail`, `code: analysis_rejected`, `reason` (the first of `reasons`), `reasons`, `fields`, `file_index` (the file the quality gate rejected, else `null`), `manual_entry_allowed`; a rejection stored before `reasons` existed is answered with `reasons: [reason]` and `file_index: null` |
| `503` | Could not be completed (the same id can be retried until its runs are spent) | `detail`, `code`, `manual_entry_allowed` |
| `409` | `analysis_consumed`, `analysis_in_progress`, `analysis_attempts_exceeded` (+ `manual_entry_allowed`) | `detail`, `code` |
| `500` | Unexpected error (the claim is given back; the run is charged when the provider was already called) | `detail` |
| `400` | `declared_type_mismatch`, `document_type_not_analyzable`, `document_type_not_allowed`, `analysis_file_missing`, `analysis_file_invalid` | `detail`, `code` |
| `404` | `analysis_not_found`, `entity_not_found` | `detail`, `code` |

`manual_entry_allowed` is `true` only for an `OWNER` and never when the reason is `wrong_document` or `cross_check_conflict` (the data saved first wins).

| Provider failure class | Analysis | Response | Ops |
|---|---|---|---|
| `transient` | `failed` | `503 provider_unavailable` | info |
| `quota_or_billing` | `failed` | `503 ai_service_unavailable` | error log with `alert: ai_provider_quota_or_billing` |
| `configuration` | `failed` | `503 ai_service_unavailable` | error log with `alert: ai_provider_configuration` |
| `circuit_open` | `failed` | `503 ai_service_unavailable` | breaker opened by one of the two above (no provider call) |
| `output_limit` | `failed` | `503 extraction_failed` | error log with `alert: ai_provider_output_limit` |
| `input` | `rejected` | `422 unreadable` | info |
| `content_blocked` | `rejected` | `422 document_not_processable` | warning log with the block reason |

Level-2 rejections (`wrong_document`, `missing_key_fields`, `validation_failed`, `cross_check_conflict`) and quality reasons (`unreadable`, `document_not_found`, `too_dark`, `blurry`) are `422` too.

### Persistence

`status`, `reason`, `detected_type`, `extracted_fields` (level-2 `fields`), `prefill` (form prefill plus `expiry_date`; `null` for a rejected document), `model_version`, `analyzed_at`, `analysis_started_at`, `attempts` (runs) and `result` (the response body without `manual_entry_allowed`, `unreadable_fields`, `expiry_source`, the level-1 `to_dict()` and the `context` it was validated for). Raw model output and file contents are never stored.

Cost: `input_tokens`, `output_tokens` and `estimated_cost` are the **total of every provider call of every run** (each call is billed); `duration_ms` and `model_version` are the last run's. `provider_calls` keeps one entry per call: `run`, `attempt`, `at`, `duration_ms`, `outcome` (`ok`, `transient`, `timeout`, `connection`, `malformed_output`, `quota_or_billing`, `configuration`, `content_blocked`, `output_limit`, `input`), `http_status`, `provider_status`, `provider_reason`, tokens and `estimated_cost` (`null` when no response came back: timeout or connection) and `model_version`. `document` has no cost columns: the totals stay in `document_analysis`, which is kept once consumed and linked by `document.analysis_id`.

### Logging

One line per request, `document_analysis {json}`: analysis id, declared and entity type, duration per step (`preconditions`, `download`, `quality`, `extraction`, `validation`, `persist`), the quality metrics per file (`quality`: format class, reasons and numbers), attempts, outcome and status code; on provider errors also `error_class`, `provider_code`, `provider_status`, `provider_reason` and `alert`. Never extracted values, file contents, URLs or the key.

### Frontend flow

1. `POST .../analysis/upload-url` → PUT each file to its URL.
2. `POST .../analysis` with the `analysis_id`, the slot type and the form's `entity_type` (and the ids already analyzed in the same registration). Abort after about 65 s; on `409 analysis_in_progress` wait a few seconds and call again with the same id; on `422` / `503` show the reason and, if `manual_entry_allowed`, the manual entry (on `503` also "retry" with the same id). On `200`, show each warning on its `form_fields` inputs.
3. Save the section with `analysis_ids` (or `manual_analysis_ids` for an owner's manual entry); the section promotes the analyses.

---

## 🖼️ Document quality gate (PGZ-165)

`app/documents/quality/`: checks every file **before** it is sent to Gemini. The gate is **permissive**: it rejects only files that are clearly unusable, and the strict per-document validation plus the user's confirmation of the prefill protect against wrong extractions (decision and measurements in the Confluence page "PGZ-203 — Spike outcome: document quality gate before Gemini").

### Checks

| Reason | When | Tip for the user (frontend) |
|---|---|---|
| `unreadable` | The file cannot be decoded (corrupt image or PDF), is over the pixel cap (16 MP PNG/WebP, 100 MP JPEG, read from the header) or the PDF is over the page limit of its type | "No pudimos abrir el archivo; súbelo de nuevo" |
| `document_not_found` | Fewer than 6 text-like tiles: no document or no text visible | "Encuadra el documento completo" |
| `too_dark` | Mean luminance of the text-like tiles under 20, or a near-black frame (also `document_not_found`) | "Toma la foto con más luz" |
| `blurry` | Tile sharpness p90 under 1.0 (provisional) | "Toma la foto sin moverte y con el documento enfocado" |

- **Metrics** (`metrics.py`): a grayscale copy with a 1600 px long side is split into 64 px tiles; only text-like tiles (standard deviation ≥ 18) count. Sharpness is the p90 of each tile's gradient energy (mean squared difference of neighbouring pixels) divided by its standard deviation. Glare (share of text tiles whose darkest 5 % is lighter than 110), motion anisotropy, brightness, resolution, EXIF rotation and the detected angle are **logged only**.
- **All reasons** of a file are reported (`reasons`), in the order above; the gate stops at the first rejected file (`file_index`).
- **Large JPEGs** are decoded with Pillow's draft mode (long side ≥ 2048 px), so a 50 MP photo is never decoded at full size.
- **Photos turned upright**: the EXIF orientation is always applied; then a small ONNX model (`models/doc_orientation.onnx`, PP-LCNet doc orientation, Apache-2.0, provenance in `models/README.md`) detects 0/90/180/270° and the photo is rotated only with confidence ≥ 0.85 (on our samples turned to the four angles: no wrong rotation from 0.8 up, the highest wrong guess was 0.79). A turned photo is sent as JPEG (quality 95, long side ≤ 4096 px); an untouched photo is sent as uploaded. The model runs only on files that passed the checks. There is no perspective correction (the classic contour detection missed most real photos in the spike).
- **PDFs**: only the pages of the type's page strategy are checked, after the page limit (read from the declared page count first). Every selected page is rendered at 200 DPI (scaled down to stay ≤ 8 MP) and measured, with or without a text layer: only the image quality decides (a scan with an OCR layer or a scanning-app watermark is judged like any other scan; born-digital pages measure far above the threshold). The PDF is always sent unchanged.
- **Failures**: bad input is `unreadable`; an unexpected error inside the gate is logged and the file is sent unchanged (fail open).
- **Resources**: everything runs in the worker thread of the request, single-threaded (`onnxruntime` with one thread). Image libraries and the model load on the first analysis of each worker. Dependencies: `numpy`, `Pillow`, `pypdfium2` (no poppler binary) and `onnxruntime`; no OpenCV, PyMuPDF (AGPL), Tesseract or torch. The normalized image is never stored.

### Thresholds and re-calibration

`QualityConfig` (`app/config/constants.py`) holds the thresholds per format class: `card` (`CARD_TYPES`: INE, circulation card, driver's license) and `page` (every other type). Both classes use the same values today.

The blur threshold is **provisional**. The spike's sharpness formula was not recorded, so it was re-calibrated on our consented samples (kept outside the repository): every good file must pass with margin (lowest good sharpness 1.9) and a Gaussian blur of σ ≥ 3 px at 1600 px, where small print is no longer legible, must be rejected (σ = 3 gives at most 1.0). To re-calibrate with production data:

1. Collect the `quality` metrics of the `document_analysis` log lines together with the analysis outcome (accepted, or rejected by validation for missing or failed key fields).
2. Reject only where at least 80 % of the rejected files are model failures and at most 5 % of good files are rejected (upper confidence bound ≤ 10 %), as in the spike.
3. Change the value in `QualityConfig.THRESHOLDS` and the unit tests that pin it.

## 🔎 Document extraction service (Gemini)

`app/documents/extraction/` reads the files of one analysis and returns the type it sees plus the raw fields of the declared type. It is used by the synchronous analysis endpoint (PGZ-124); validation and prefill (PGZ-169/170/171) work on its output.

```python
from app.documents.extraction import ExtractionFile, ExtractionOptions, get_document_extractor

result = await get_document_extractor().extract(
    [ExtractionFile(front_bytes, "image/jpeg"), ExtractionFile(back_bytes, "image/jpeg")],  # INE: two parts, one call
    "ine",
    ExtractionOptions(analysis_id=str(analysis.id), attempt=1),
)
result.detected_type, result.issuing_state, result.expiry_source, result.fields  # raw values, strings or None
result.unreadable_fields  # printed but not legible (their value is None)
result.input_tokens, result.output_tokens, result.estimated_cost, result.duration_ms, result.pages_sent
```

- `DocumentExtractor` (protocol, `base.py`) is what the pipeline and the tests depend on; `GeminiExtractor` (`gemini.py`) is the only implementation. It uses the async client (`client.aio`), so it never blocks the event loop.
- Files are always sent **inline as bytes** (`Part.from_bytes`), never through the Files API (it keeps a copy at Google) and never as URLs. The quality gate (PGZ-165) returns normalized bytes, and PDFs are split before sending anyway.
- Structured output: a response schema per type (every field a nullable string) plus `detected_type` (any `DocumentType` value or `unknown`), `issuing_state` and `expiry_source` (`printed` / `rule` / `none`). The prompt treats the declared type as a hint and tells the model never to invent dates.
- Empty fields: a `None` value listed in `unreadable_fields` is printed but not legible (an extraction error); a `None` value not listed is not printed on the document (fine). The model cannot flag what it cannot see at all (a cut-off half), so validation (PGZ-170) must also treat an empty `expected_fields` entry as an error.
- Errors (`errors.py`, `classifier.py`): every provider error is classified from its HTTP code **and** its body (`ErrorInfo.reason`, `QuotaFailure` quota id, `RetryInfo.retryDelay`, the message of a `400 INVALID_ARGUMENT`) and from the response (`promptFeedback.blockReason`, `finishReason`). Transient failures (`408`, per-minute `429`, `5xx`, any other unrecognized `4xx` such as `409 ABORTED` or `499 CANCELLED`, timeouts, connection errors, malformed or empty output) raise `ProviderUnavailableError` with `retry_after`; a `400` that is not a known input error, `401`, `403` and `404` are `configuration` (the request is the same for every document except the file, and the API reports a wrong key, model or setting that way); the rest raise `ExtractionError` with its `error_class` (`quota_or_billing`, `configuration`, `input`, `content_blocked`, `output_limit`). **The extractor never sleeps or retries** (the SDK runs with its default "never retry" policy); `extract_with_retries` (`retry.py`) does. The classifier tests replay real responses captured from the API and the PoC, plus documented synthetic ones (`tests/fixtures/gemini_errors/`, each with its `source`).
- Facts captured from the API (2026-12-06): an invalid key is `400 INVALID_ARGUMENT` with `ErrorInfo.reason = API_KEY_INVALID` (not `401`); a deadline under 10 s is rejected (`400`); a daily free-tier quota `429` carries a short `retryDelay` (8 s), so quotas are told apart by the quota id (`...PerDay...` vs `...PerMinute...`), never by the delay; corrupt files and unsupported MIME types are `400 INVALID_ARGUMENT` without details.
- Call log: one line per provider call, `document_extraction_call {json}` with analysis id, declared and detected type, files, pages sent, model, attempt, duration, tokens, estimated cost, outcome and, on errors, `error_class`, `provider_status` and `provider_reason`. It never contains extracted values, file contents, URLs or the key.
- Cost: `ExtractionConfig.GEMINI_PRICES` (USD per 1M tokens, output includes thinking tokens). Confirm them against Google's price list.
- Size limits: each file up to `UPLOAD_MAX_DOCUMENT_BYTES` (empty files are rejected), each PDF up to the page limit of its type, and the sum after the page split up to `ExtractionConfig.INLINE_REQUEST_MAX_BYTES` (50 MB) → `InputTooLargeError`.

### Page strategy

Set per type with `default_pages` in its JSON definition: `"all"` or `{"first": n, "last": m}`. Images always count as one page. PDFs are split with `pypdf`; a PDF that keeps every page is sent unchanged. There is no page-count limit on uploads, only the size limit.

Before splitting, a PDF with more pages than `max_pages` of its type (default `10`, `DEFAULT_MAX_PAGES`) is rejected with `InputTooLargeError`. The count is read from the PDF's page tree first (cheap), so a hostile file with thousands of nearly empty pages, which stays far below the size limit, is rejected without walking its pages; the real count is checked again after reading.

| Type | Pages sent | Max pages |
|---|---|---|
| `amortization_table` | first page | 60 |
| `credit_contract` | first 2 + last | 60 |
| `insurance_policy` | first 2 | 30 |
| `invoice` | first 3 | 10 |
| `ine`, `circulation_card` | all | 5 |
| `driver_license`, `invoice_letter`, `tax_status_certificate`, `proof_of_address` | first 3 (`ExtractionConfig.DEFAULT_PAGES`) | 5 |

Measured with `pypdf` 7.2.0 (which already caps decompression at 75 MB and the size of arrays it parses): a 1 MB compression bomb that inflates to 1 GB is split in 0.06 s because the split does not decompress page content; a 2.4 MB PDF with 20,000 blank pages took 1.9 s to read and split before the limit, and its page count is read in about 0.15 s.

### Adding a new document type

1. Add the value to `DocumentType` (`app/enum/document.py`). The column is a `String(40)`, so no migration is needed.
2. Create `app/documents/doc_types/<type>.json`; the registry loads it at import time and fails if the name is not a `DocumentType`:
   - `name`, `label_es`, `allowed_entity_types`, `has_expiry`, `ai_analyzable` (and `max_files` if it has several parts, `max_pages` for analyzable types).
   - For extraction: `document_label` (English description for the prompt), `expected_doc_type` (words of the printed title), `expiry_field` (field holding the expiry, or `null`), `default_pages` (optional), `fields` (name → generic description), `expected_fields` / `optional_fields`, `validation` (see [Document validation, level 1](#-document-validation-level-1)), `form_mapping` (see [level 2](#-document-validation-level-2)), `acceptance` and `extra_instructions` (type-specific hints, kept generic).
3. If it can be uploaded in a registration flow, add it to `_REGISTRATION_CANDIDATES` in `app/documents/registry.py`.
4. Add it to the tests of `tests/unit/documents/` (registry, prompt, page strategy).

The pre-commit JSON hook reformats the definition (2-space indent, non-ASCII escaped); that is expected.

Opt-in integration test against the real API (skipped by default):

```bash
RUN_GEMINI_INTEGRATION=1 GEMINI_SAMPLE_TYPE=ine GEMINI_SAMPLE_FILES="front.jpg;back.jpg" pipenv run pytest tests/integration -q --no-cov
```

---

## 🚗 Car data model

### Statuses (`CarStatus`)

| Value | Label (frontend) | Set by |
|---|---|---|
| `AVAILABLE` | Disponible | Creation, unarchive, `PATCH /management/cars/{id}/status` |
| `RENTED` | Rentado | `PATCH /management/cars/{id}/status` |
| `IN_REPAIR` | En reparación | `PATCH /management/cars/{id}/status` |
| `ARCHIVED` | Archivado | `PATCH /management/cars/{id}/archive` only |

`ARCHIVED` always goes with `archived_at`: archiving sets both, unarchiving moves the car to `AVAILABLE` and clears `archived_at`. The status endpoint answers `400` with code `car_status_not_assignable` for `ARCHIVED` and `400` for an archived car. The list endpoint returns `ARCHIVED` cars only with `archived=true`.

### Transmission (`CarTransmission`)

`TM` (manual), `TA` (automatic) and `TA_CVT` (automatic CVT). The folio uses `(TA)` for both `TA` and `TA_CVT`, so existing and new folios keep the same format.

### Legal owner (`LegalOwnerType`)

`legal_owner_type` is `PERSON` or `COMPANY` (PGZ-207). A person has `legal_owner_name` (given names) and `legal_owner_surnames`; a company has only `legal_owner_name`, its whole legal name with the legal form (up to 150 characters), and `legal_owner_surnames` is `null`. `POST /management/cars` defaults the type to `PERSON` and answers `422` when the surnames do not fit it. `PATCH` validates the resulting car: changing to `COMPANY` needs `legalOwnerSurnames: null` in the same request, changing to `PERSON` needs surnames, and any change of type needs `legalOwnerName` in the same request, otherwise `422` with code `legal_owner_invalid`. An analysis stored before the owner type existed is still accepted when it is validated again, without the owner prefill. The `ck_car_legal_owner_surnames_by_type` constraint enforces the same rule in the database. The folio prefix `PG` still comes from `legalOwnerIsPegazzo` in the folio endpoint.

### Colors

`color` must be one of `Blanco, Negro, Gris, Plata, Rojo, Azul, Verde, Amarillo, Naranja, Café, Beige, Dorado, Morado, Rosa` (`app/utils/car.py`, `CAR_COLORS`). Accents and case are ignored and the canonical spelling is stored (`cafe` → `Café`). It is only validated when it is sent, so a car with a legacy color can still be edited. `agency_color` is free text stored with capitalized words (`gris plata` → `Gris Plata`).

### Tires (`car_tire`)

One row per position (`FL`, `FR`, `RL`, `RR`, unique per car) with `brand`, `mileage_km` (≥ 0) and `specification` (`185/65 R15`), all optional. Car responses return them as `tires`, sorted by position. They are captured by the technical section of the registration (PGZ-183), not by `POST` / `PATCH /management/cars`.

### Other fields

- `financing_contract_number`: optional, cleared when `is_financed_liquidated` is true.
- `notes`: read from `details.notes` and returned at the top level of the car responses.
- `unit_value`, `public_vehicle_registry` and `alta_public_vehicle_registry` were removed; requests that still send them are accepted and the fields are ignored.

### Insurance policies (`car_insurance_policy`)

A car has up to two policies at the same time, of any origin (`InsurancePolicyConfig.MAX_PER_CAR`). A car without policies is valid; the completeness of the policies section belongs to the sectioned registration (PGZ-183).

| Field | Notes |
|---|---|
| `insurance_provider_id` | Must exist |
| `policy_number` | Up to 30 characters, not unique (cars of a fleet may share a policy) |
| `origin` | `PLATFORM` (Plataforma, included by the platform) or `PARTICULAR` (Particular, contracted by the owner) |
| `coverage_package` | Optional free text printed on the policy as "Paquete" (`AMPLIA`, `LIMITADA`…); same name as the extraction field `package` |
| `start_date` | Optional, must be before `expiration_date` |
| `expiration_date` | Cannot be in the past when it is sent |
| `agent_name`, `agent_phone`, `agent_email` | Optional agent contact |

Endpoints (`OWNER`, `ADMIN`):

| Method | Path | Errors |
|---|---|---|
| `POST` | `/management/cars/{car_id}/policies` | `400 car_policy_limit_reached` when the car already has two |
| `PATCH` | `/management/cars/{car_id}/policies/{policy_id}` | Only the fields sent are validated and changed; `coverage_package`, `start_date` and the agent fields accept `null` |
| `DELETE` | `/management/cars/{car_id}/policies/{policy_id}` | |

Every endpoint answers `404` for a car that does not exist or was deleted and for a policy of another car, `400` for an insurer that does not exist or an expiration in the past, and `400 policy_start_not_before_expiration`. The two-policy limit is counted under a lock on the car row, so two concurrent requests cannot add a third policy. The car detail returns `policies[]` (insurer, policy data, agent contact and `expiryStatus`) instead of the former `insurance` block, and the car create / update / list responses no longer have `insuranceProviderId`, `policyNumber`, `policyExpirationDate` and `policyType` (requests that still send them are accepted and the fields are ignored).

Telephones (`agent_phone` and each insurer telephone, `Telephone` in `app/schemas/types.py`) accept digits, spaces, hyphens, parentheses and a leading `+`, up to 20 characters with at least 7 digits, stored trimmed. Emails are validated with `email-validator` and stored lower-cased.

### Insurance providers (`insurance`)

`name` is unique ignoring case (index `uq_insurance_name_lower`), `email` is optional and `telephones` is optional with each item validated. `carCount` is the number of distinct cars with at least one policy of the insurer, and deleting an insurer answers `400 insurance_in_use` while a policy uses it.

---

## ✅ Document validation, level 1

`app/documents/validation/` turns a raw `ExtractionResult` into a per-field check with `validate_level1(extraction, declared_type)`. It is pure code: no model call, no database, no logging. The mapping to the forms, the cross-checks and the acceptance rule are level 2 (PGZ-171); the endpoint that persists the result is PGZ-124.

Every field of the type appears in the result:

```json
{
  "fields": {
    "rfc": {"value": "CLV0602102I4", "check": "corrected", "raw_value": "CLV060210214"},
    "issue_date": {"value": "2024-03-15", "check": "pass", "raw_value": "15/03/2024"},
    "validity": {"value": "CONDICIONADA", "check": "unverified", "reason": "non_date_value"},
    "card_number": {"value": null, "check": "unverified", "reason": "not_present"}
  },
  "reasons": ["type_mismatch"]
}
```

- `value` is the normalized value; `raw_value` is what the model read, only when it differs.
- `check`: `pass`, `fail`, `corrected` (look-alike correction) or `unverified` (no rule applies, a well-formed `person_name`, absent optional field, or a validity word).
- A field in `unreadable_fields` is `fail` / `unreadable`. An absent key or expected field is `fail` / `missing`, even if the model did not flag it. Any other absent field is `unverified` / `not_present`. A not-applicable marker (`NA`, `N/A`, `N.A.`, `S/P`, `NO APLICA`, `SIN PLACAS`, `ABSENT_VALUES` in `engine.py`) counts as absent.
- `reasons` are document level: `type_mismatch` when `detected_type` differs from the declared type, and the consistency failures.

### Rule catalog

Declared per type in the `validation` block of `app/documents/doc_types/<type>.json`. Key fields are the ones that make the document not acceptable when they are missing or fail (PGZ-171). `key_fields_when` adds key fields by the trusted value of another field (`{"field": "owner_type", "values": {"PERSON": [...], "COMPANY": [...]}}`); they are required in level 1 and checked by the acceptance rule only for that value.

| Type | Key fields | Rules (field: validators) | Consistency |
|---|---|---|---|
| `circulation_card` | `plate`, `vin`, `engine_number`, `brand`, `model_line`, `year`, `owner_type`; plus `owner_given_name`, `owner_surnames` for a `PERSON` or `owner_name` for a `COMPANY` | `owner_type`: `owner_type`<br>`owner_given_name`, `owner_surnames`: `person_name`<br>`rfc`: `rfc`<br>`curp`: `curp`<br>`plate`: `plate`<br>`vin`: `vin`<br>`year`: `year`<br>`issue_date`: `date`<br>`validity`: `date`<br>`registration_number`: `regex:\d{10}`<br>`card_number`: `regex:\d{10,11}` | `dates_in_order` (issue_date, validity)<br>`rfc_owner_type` (rfc, owner_type) |
| `ine` | `curp`, `given_name`, `first_surname`, `expiry_year` | `full_name`, `given_name`, `first_surname`, `second_surname`: `person_name`<br>`curp`: `curp`<br>`clave_elector`: `regex:[A-Z]{6}\d{8}[HM]\d{3}`<br>`date_of_birth`: `date`<br>`expiry_year`: `expiry_year`<br>`issue_year`: `year`<br>`gender`: `sex`<br>`postal_code`: `postal_code`<br>`id_number`: `regex:IDMEX\d{10}` | `curp_birth_date` (curp, date_of_birth)<br>`curp_sex` (curp, gender)<br>`elector_key_birth_date` (clave_elector, date_of_birth)<br>`elector_key_sex` (clave_elector, gender)<br>`dates_in_order` (issue_year, expiry_year)<br>`birth_before_issue_year` (date_of_birth, issue_year) |
| `invoice` | `vin`, `invoice_number` | `folio_fiscal`: `regex:[0-9A-F]{32}`<br>`issue_date`: `date`<br>`issuer_rfc`: `rfc`<br>`customer_rfc`: `rfc`<br>`model_year`: `year`<br>`vin`: `vin`<br>`subtotal`: `amount`<br>`iva`: `amount`<br>`total`: `amount` | `amounts_sum` (subtotal, iva, total) |
| `invoice_letter` | `contract_number`, `vin` | `vin`: `vin`<br>`letter_date`: `date`<br>`amount`: `amount`<br>`model_year`: `year` | - |
| `insurance_policy` | `insurer`, `policy_number`, `coverage_start`, `coverage_end`, `vin` | `insured_name`: `person_name`<br>`policy_number`: `non_empty`<br>`coverage_start`: `date`<br>`coverage_end`: `date`<br>`issue_date`: `date`<br>`rfc`: `rfc`<br>`postal_code`: `postal_code`<br>`model_year`: `year`<br>`vin`: `vin`<br>`net_premium`: `amount`<br>`policy_fee`: `amount`<br>`iva`: `amount`<br>`total_premium`: `amount` | `dates_in_order` (coverage_start, coverage_end) |
| `tax_status_certificate` | `rfc`, `full_name` | `full_name`: `person_name`<br>`rfc`: `rfc`<br>`curp`: `curp`<br>`postal_code`: `postal_code`<br>`issue_date`: `date` | `rfc_curp` (rfc, curp) |
| `credit_contract` | none yet | `quote_date`: `date`<br>`vehicle_year`: `year`<br>`vehicle_price`: `amount`<br>`down_payment`: `amount`<br>`amount_financed`: `amount`<br>`loan_term_months`: `regex:\d{1,3}`<br>`monthly_payment`: `amount` | - |

`driver_license`, `proof_of_address` and `amortization_table` have no fields yet (PGZ-166); evidence-only types are not analyzed.

### Validators

| Name | Rule |
|---|---|
| `curp` | 18 characters, RENAPO format and verifier digit; look-alike correction |
| `rfc` | 12 or 13 characters, SAT format and check character; `XAXX010101000` / `XEXX010101000` always pass; look-alike correction |
| `vin` | 17 characters without I, O or Q (look-alike correction when one is read); a wrong position-9 check digit is `vin_check_digit` |
| `clabe` | 18 digits (look-alike correction when a letter is read), Banxico control digit and a bank code in `banks.py` (Banxico SPEI participants, date in the file) |
| `plate` | 5 to 8 letters or digits with at least one digit (permissive on purpose) |
| `date` | normalized to `YYYY-MM-DD` (`dd/mm/yyyy`, `dd-mm-yyyy`, Spanish months, two-digit years: `00`-`49` → 2000s); a validity word (`CONDICIONADA`, `PERMANENTE`, `INDEFINIDA`) is `non_date_value` |
| `year` / `expiry_year` | four digits from 1900 to next year / to 10 years ahead |
| `postal_code` | 5 digits |
| `amount` | decimal without `$`, `MXN`, `M.N.` or thousands separators |
| `non_empty` | any non-blank value |
| `sex` | `H`, `M` or `X` (also `HOMBRE` / `MUJER`) |
| `owner_type` | `PERSON` or `COMPANY` |
| `person_name` | letters (accents, `Ñ`, `Ü`), spaces, `- . , &` and apostrophes (`'`, `’`, `‘`, `` ` ``, `´`); a digit or another symbol is `format`. A well-formed name stays `unverified` (the format does not prove it was read right). The punctuation of a legal entity name (`PEGAZZO, S.A. DE C.V.`) is accepted |
| `regex:<pattern>` | the compact value (upper case, no spaces, hyphens or dots) matches the pattern |

**Look-alike correction**: when a `curp` or `rfc` fails, or when a `vin` or `clabe` has a character its format does not allow (an `I`, `O` or `Q` in a VIN, a letter in a CLABE), every single-character swap of `1/I`, `0/O`, `5/S`, `8/B`, `2/Z` is tried, only where the format allows the other class (a digit position never gets a letter). The value is `corrected` only if exactly one candidate passes; otherwise the field keeps its failure.

**Consistency checks**: `curp_birth_date`, `curp_sex`, `elector_key_birth_date`, `elector_key_sex`, `amounts_sum` (`subtotal + iva = total`, tolerance `AMOUNT_TOLERANCE` = 1.00), `dates_in_order`, `birth_before_issue_year` (the birth year is before the four-digit issue year), `rfc_curp` (a 13-character person RFC encodes the same `YYMMDD` as the CURP; a 12-character legal entity RFC and the generic `XAXX010101000` / `XEXX010101000` are not compared) and `rfc_owner_type` (a 12-character RFC belongs to a `COMPANY`, a 13-character one to a `PERSON`; generic RFCs pass). They run only when all their fields `pass` or are `corrected`. In level 2, a failing check that includes a key field rejects the document (`validation_failed`): a birth date or sex that contradicts the CURP of an INE, reversed coverage dates of a policy. A check without key fields can name a `distrust` field, the value without a check digit (`total` of `amounts_sum` in the invoice): when the check fails, that field becomes `fail` with the check reason, so it is neither prefilled nor cross-checked.

### Reason codes

`ValidationReason` (`app/enum/document.py`): `format`, `length`, `out_of_range`, `check_digit`, `vin_check_digit`, `unknown_bank`, `unreadable`, `missing`, `not_present`, `non_date_value`, `inconsistent_birth_date`, `inconsistent_sex`, `inconsistent_owner_type`, `amounts_mismatch`, `dates_out_of_order`, `type_mismatch`.

`NON_BLOCKING_REASONS` (`vin_check_digit`) are flags, never proof: level 2 excludes them from the acceptance rule even on key fields.

### Adding a rule

1. Use an existing validator in the type's `validation.rules` (`"field": ["date"]`), or `regex:` for a simple pattern.
2. For a new kind of value, add a function to `rules.py` that returns an `Outcome` (normalized value, check, reason) and register it in `VALIDATORS`; a new consistency check goes in `consistency.CHECKS`.
3. `tests/unit/documents/validation/test_doc_type_rules.py` fails if a definition names an unknown validator, check or field.

---

## 🧭 Document validation, level 2

`validate_level2(level1, extraction, declared_type, *, entity_type, siblings=None, entity=None, insurer_catalog=())` (`app/documents/validation/level2.py`) maps the level-1 result to the registration form of `entity_type`, cross-checks it and decides whether the document is acceptable. Pure code like level 1; the analysis endpoint (PGZ-124) provides the inputs and persists `to_dict()`:

- `siblings`: level-1 results of the other documents of the same registration, keyed by document type.
- `entity`: the form fields of the entity when it already exists (later sections).
- `insurer_catalog`: `(id, name)` of the insurers.

```json
{
  "fields": {
    "vin": {"value": "MR2BF8C30P0014382", "check": "corrected", "raw_value": "MR2BF8C30P00A4382"},
    "insurer": {"value": "QUALITAS COMPAÑIA DE SEGUROS, S.A. DE C.V.", "check": "unverified"}
  },
  "prefill": {"insurance_provider_id": 1, "policy_number": "EM 44238637", "start_date": "2024-03-01", "expiration_date": "2025-03-01"},
  "warnings": [{"code": "field_unverified", "field": "insurer", "form_fields": ["insurance_provider_id"]}],
  "expiry_date": "2025-03-01",
  "acceptable": true,
  "rejection_reason": null,
  "rejected_fields": []
}
```

`check` adds `conflict` to the level-1 values. `ai_sourced_form_fields(entity_type)` returns the mapped form fields (the fields filled from documents, PGZ-184).

Every form field has one owner document: only its mapping fills the field, and other documents with the same value only cross-check it (the INE fills the name and CURP of an associate; the tax status certificate fills the RFC and checks the CURP). `financing_agency` is filled by `credit_contract` or `invoice_letter`, whichever can read it; it is not a key field. The credit contract `start_date` of PGZ-171 is not mapped to `financing_purchase_date`: the contract only has `quote_date`, which is not necessarily the purchase date, so that field stays manual.

### Form mapping

Declared per type and entity in the `form_mapping` block of the doc type JSON (form field ← extracted field). It is the contract with the registration forms (PGZ-188, PGZ-191, PGZ-194): keep the form field names stable. Several sources are joined with one space; `{"by": "owner_type", "PERSON": ..., "COMPANY": ...}` takes the source of the trusted value of that field, and the form field is not mapped when the value is not trusted or has no source; `title_words` trims, collapses spaces and capitalizes words; `insurer_catalog` matches the insurer name (accents, punctuation, `S.A. de C.V.`, `Seguros` ignored) against the catalog.

| Type | Entity | Form field ← extracted field |
|---|---|---|
| `circulation_card` | `car` | `plate` ← `plate`<br>`vin` ← `vin`<br>`engine_serial_number` ← `engine_number`<br>`make` ← `brand`<br>`model` ← `model_line`<br>`year` ← `year`<br>`passengers_number` ← `passengers`<br>`legal_owner_type` ← `owner_type`<br>`legal_owner_name` ← `owner_given_name` (`PERSON`) or `owner_name` (`COMPANY`)<br>`legal_owner_surnames` ← `owner_surnames` (`PERSON` only) |
| `invoice` | `car` | `bill_number` ← `invoice_number`<br>`unit_billing_value` ← `total`<br>`agency_color` ← `color` (title_words) |
| `invoice_letter` | `car` | `financing_agency` ← `financier`<br>`financing_contract_number` ← `contract_number` |
| `insurance_policy` | `car` | `insurance_provider_id` ← `insurer` (insurer_catalog)<br>`policy_number` ← `policy_number`<br>`start_date` ← `coverage_start`<br>`expiration_date` ← `coverage_end` |
| `credit_contract` | `car` | `financing_agency` ← `financier`<br>`financing_term_months` ← `loan_term_months` |
| `ine` | `driver` | `name` ← `given_name`<br>`surnames` ← `first_surname` + `second_surname`<br>`identification_number` ← `curp` |
| `ine` | `associate` | `name` ← `given_name`<br>`surnames` ← `first_surname` + `second_surname`<br>`curp` ← `curp`<br>`birth_date` ← `date_of_birth` |
| `tax_status_certificate` | `associate` | `rfc` ← `rfc` |

`driver_license`, `proof_of_address` and `amortization_table` have no mapping until their fields are defined (PGZ-166). The address is never prefilled for associates.

### Prefill rule

The minimum data of a registration comes from the key fields: if one cannot be read, the document is rejected (an `ADMIN` uploads a clearer one or asks an `OWNER`). For an acceptable document, every form field ends in one of these states (PGZ-184 applies the locks):

| Field | Prefill | `ADMIN` | Warning |
|---|---|---|---|
| `pass` / `corrected` | yes | locked | no |
| `unverified` with a value | yes | editable | `field_unverified` |
| VIN with a wrong check digit | yes | editable | `field_failed` (`vin_check_digit`) |
| Blocking `fail` (or the `distrust` field of a failing check) | no, empty | cannot fill it; the `OWNER` completes it later | `field_failed` |
| Not in the document | no, empty | — | no |

Every field required to save a section is either a key field or optional at registration (engine number and legal owner are key fields of the circulation card; passengers, invoice value and the associate birth date are optional, PGZ-183 / PGZ-190).

`is_prefillable` (`mapping.py`): a field with a value is prefilled when it is `pass`, `corrected` or `unverified`, and when it failed only for a reason in `NON_BLOCKING_REASONS`. Any other `fail` is not prefilled. A form field built from several fields (surnames) is skipped when its first source is not prefillable or another source failed or is unreadable; a source that is not present is left out. A document that is not acceptable gets no prefill.

### Acceptance rule

Not acceptable (`422`) when:

| `rejection_reason` | When |
|---|---|
| `wrong_document` | `detected_type` differs from the declared type |
| `missing_key_fields` | a key field is missing or unreadable (`rejected_fields` also lists the failed ones) |
| `validation_failed` | a key field failed for a reason outside `NON_BLOCKING_REASONS`, or a consistency check that includes a key field failed |
| `cross_check_conflict` | a cross-checked field clearly differs from the entity or from another document (`rejected_fields` lists them): the value saved first wins |

A `corrected` key field is acceptable. Non-key failures and consistency failures without key fields do not reject the document. A rejected document has no prefill and no warnings: `rejection_reason` and `rejected_fields` explain it. The `acceptance` block of the definitions (spike quorum) is not part of the rule.

### Cross-checks and tolerances

Declared in `validation.cross_checks`. A clear difference turns the field into `conflict` with `reference_value` and rejects the document (`cross_check_conflict`). A difference within tolerance takes the reference value as `corrected`, with the value read as `raw_value` and no warning. The entity is compared first. Only values that would be prefilled are compared. Cross-checks are declared by the document that does not own the value, against its owner.

| Type | Field | Comparison | Reference |
|---|---|---|---|
| `invoice` | `vin` | `code` | `circulation_card.vin`, entity `vin` |
| `invoice` | `engine_number` | `code` | `circulation_card.engine_number`, entity `engine_serial_number` |
| `invoice_letter` | `vin` | `code` | `circulation_card.vin`, entity `vin` |
| `insurance_policy` | `vin` | `code` | `circulation_card.vin`, entity `vin` |
| `insurance_policy` | `plates` | `code` | `circulation_card.plate`, entity `plate` |
| `ine` | `full_name` | `name` | `driver_license.full_name`, entity `name` + `surnames` |
| `tax_status_certificate` | `curp` | `code` | `ine.curp`, entity `curp` |
| `tax_status_certificate` | `curp` | `curp_birth_date` | `ine.date_of_birth`, entity `birth_date` |
| `tax_status_certificate` | `rfc` | `rfc_birth_date` | `ine.date_of_birth`, entity `birth_date` |

- `code`: compact values. Fields of `ValidationConfig.LONG_FIELD_MIN_LENGTH` (10) or more characters are close with a matching ratio ≥ `LONG_FIELD_MIN_RATIO` (0.9); shorter fields are close with at most `SHORT_FIELD_MAX_DIFF` (1) edit, only if another key field of the document matches a reference exactly.
- `name`: upper case, no accents or punctuation, any word order, `MA.` / `GPE.` / `FCO.` expanded; an initial (`J.`) matching a name is close; otherwise close with a ratio ≥ 0.9.
- `curp_birth_date`: the birth date encoded in the CURP against an ISO date.
- `rfc_birth_date`: the `YYMMDD` of a 13-character person RFC against an ISO date. A legal entity or generic RFC is `NOT_COMPARABLE`: that outcome is ignored.

### Expiry date

For `has_expiry` types, the normalized value of `expiry_field` (`YYYY-MM-DD`; an INE `expiry_year` gives `YYYY-12-31`). `null` when the model reports `expiry_source = none`, the field failed, or it holds a word such as `CONDICIONADA` or `PERMANENTE`.

### Warning codes

Warnings are returned only for acceptable documents, and only when there is something to do in the form. Each warning has `code`, the extracted `field` and `form_fields`, the form fields it fills, so the frontend shows it on the right input. `ValidationWarningCode` (`app/enum/document.py`): `field_failed` (with the `reason`, only for fields that fill the form), `field_unverified` (a prefilled value no rule can verify, editable for `ADMIN`), `insurer_not_in_catalog`, `insurer_ambiguous`, `name_initials_mismatch` (see below). The user-facing text is built by the frontend.

**Name initials** (`validation.name_initials`, INE only; `initials.py`): CURP positions 1, 3 and 4 against the initials of `first_surname`, `second_surname` and `given_name`. Particles (`DE`, `LA`, `DEL`, `MC`...) are skipped, `MARÍA` / `JOSÉ` give way to the next given name and `Ñ` counts as `X`. Position 2 (inner vowel, changed by the inconvenient-words rule) is not compared, nor position 3 without a second surname. The RENAPO rules have many exceptions, so a mismatch is only the `name_initials_mismatch` warning on `curp`: it never changes a field check nor the acceptance. It runs only when the CURP, first surname and given name have usable values.

---

## 🚫 Driver expulsion and re-registration block

An `OWNER` can expel a driver permanently. The CURP and the license number of an expelled driver can never be registered again, even after the driver is archived or deleted. There is no reinstatement.

| Endpoint | Roles | Result |
|---|---|---|
| `POST /management/drivers/{id}/expel` with `{"reason": "..."}` (10 to 500 characters after trimming) | `OWNER` | Sets `status = EXPELLED`, `expelled_at`, `expelled_by` and `expulsion_reason` |
| `POST /management/drivers/expelled/check` with `{"curp": "...", "licenseNumber": "..."}` (at least one) | `OWNER`, `ADMIN` | `{"expelled": true, "expelledAt": "...", "reason": "..."}` or `{"expelled": false}` |
| `GET /management/drivers/{id}` | every role that reads the detail | `expulsion: {expelledAt, reason, expelledBy}`, `null` when not expelled |
| `GET /management/drivers?status=EXPELLED` | as the list | Expelled drivers |

The check receives the identifiers in the body, never in the URL, so the CURP does not reach access logs. The registration form calls it as soon as the documents fill the CURP and license number.

Rules:

- The lookup compares the CURP and the license number upper-cased and without spaces or hyphens, and includes archived and soft-deleted drivers (`DriverRepository.find_expelled`). When several expelled drivers match, the most recent expulsion is returned.
- `DriverService.ensure_not_expelled(curp, license_number)` raises `409 driver_expelled`; driver creation calls it before the uniqueness checks, and every registration flow must call it too.
- Creating a driver with `status = EXPELLED` → `400 driver_status_not_assignable`; the only way to expel is the expel endpoint.
- `PATCH .../status` can neither set nor leave `EXPELLED` (including `EXPELLED` → `EXPELLED`) → `400 driver_status_expelled_locked`.
- `PATCH /management/drivers/{id}`: changing the CURP or the license number of an expelled driver → `400 driver_expelled_identity_locked` (other fields stay editable); giving another driver the identity of an expelled one → `409 driver_expelled`.
- Expelling an expelled driver → `400 driver_already_expelled` (the original expulsion is kept). An archived driver can be expelled; unarchiving keeps `EXPELLED`.
- Deleting an expelled (archived) driver always soft-deletes it, even without history, so the block stays.
- Guarantors are not checked. The CURP, the license number and the reason are never logged.

---

## 📂 Project Structure

```txt
pegazzo-monolith/
├── .vscode/                # VSCode workspace settings
├── alembic/                # Database migration scripts
├── app/                    # Main application package
│   ├── config/             # Application configuration
│   ├── database/           # Database setup and session management
│   ├── dependencies/       # Dependency injection for FastAPI
│   ├── errors/             # Custom error handling and exceptions
│   ├── models/             # SQLAlchemy models
│   ├── repositories/       # Data access layer
│   ├── routers/            # FastAPI routers (endpoints)
│   ├── schemas/            # Pydantic schemas (request/response validation)
│   ├── services/           # Business logic layer
│   ├── utils/              # Utility functions and helpers
│   ├── worker/             # Celery worker (tasks, retries, beat schedules)
│   └── main.py             # FastAPI entrypoint
├── scripts/                # Utility or setup scripts
├── tests/                  # Test suite
├── ...
└── README.md
```
