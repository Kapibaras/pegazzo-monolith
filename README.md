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
| `GEMINI_MODEL` | Gemini model used for extraction | `gemini-3.6-flash` | No | Local `.env` · Dokploy → API service |
| `GEMINI_TIMEOUT_SECONDS` | Timeout for a single provider call | `20` | No | Local `.env` · Dokploy → API service |
| `AI_RETRY_BUDGET_SECONDS` | Total retry budget within one request (must be `>= GEMINI_TIMEOUT_SECONDS`) | `20` | No | Local `.env` · Dokploy → API service |

> [!IMPORTANT]
> `GOOGLE_API_KEY` lives **only on the backend API service**. Do not add it to the Celery worker or beat, never log it, and never return it in `/health` or error responses.

Timeout chain that must hold: `GEMINI_TIMEOUT_SECONDS` <= `AI_RETRY_BUDGET_SECONDS` < proxy timeout (Traefik/Dokploy, manual check).

---

## 📏 Upload size limits

Files are uploaded by the browser directly to R2 with a presigned PUT; the API never receives the bytes. The limits are enforced on the server in two places: before signing (declared size) and when the upload is confirmed (stored object, read with `HEAD`).

| Variable | Purpose | Default | Where it is configured |
|---|---|---|---|
| `UPLOAD_MAX_DOCUMENT_BYTES` | Max size of a document (`pdf`, `jpeg`, `png`, `webp`): document uploads, analysis uploads and the extraction service | `15728640` (15 MB) | Local `.env` · Dokploy → API service |
| `UPLOAD_MAX_IMAGE_BYTES` | Max size of an image (`jpeg`, `png`, `webp`) | `10485760` (10 MB) | Local `.env` · Dokploy → API service |

Both must be `> 0`; the API fails at startup otherwise. **Transition:** while `UPLOAD_MAX_DOCUMENT_BYTES` is not set, the API reads the former `AI_MAX_DOCUMENT_BYTES` and logs a warning at startup, so deploying does not change the effective limit. Rename the variable in Dokploy and remove the old one.

### Before signing

`POST /pegazzo/management/documents/upload-url`, `POST /pegazzo/management/images/upload-url` and `POST /pegazzo/management/documents/analysis/upload-url` require the exact `size` in bytes of each file (`422` when missing) and answer:

- `400 empty_file` for zero bytes;
- `400 file_too_large` over the limit, with the limit in `max_bytes`: `{ "detail": "...", "code": "file_too_large", "max_bytes": 15728640 }`.

The presigned PUT signs `Content-Type` and `Content-Length`, so the client must send exactly the declared size and type.

**Cloudflare R2 does not support presigned POST** (HTML form uploads with an S3 POST policy), so the `content-length-range` condition is not available: "`POST` (multipart form uploads via HTML forms) is not currently supported" ([R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/)). The signed `Content-Length` of the PUT is the enforcement, and the check on confirmation is the second line.

### On confirmation

`POST /pegazzo/management/documents`, the image endpoints (`/images/cars/{id}/agency-image`, `/images/cars/{id}/photos`, `/images/drivers/{id}/photo`) and the image fields of `PATCH /management/cars/{id}` (`agencyImage`, `photos`) and `PATCH /management/drivers/{id}` (`photo`) check every file the entity does not reference yet (`app/services/uploads.py`):

1. The key or URL must be the one issued by the upload URL for **that entity**: `{entity_type}/{entity_id}/{uuid}.{ext}`, and images must be under our public bucket URL (`R2_PUBLIC_URL`). Anything else (another entity, a `tmp/analysis/` key, an external URL) → `400 invalid_upload_reference`.
2. A document key already used by another document → `409 document_key_in_use`.
3. The object must exist (`400 uploaded_file_missing`), be non-empty (`empty_file`), within the limit (`file_too_large`) and have an allowed content type matching the extension of its key (`uploaded_file_mismatch`). On any of these the object is **deleted** before answering `400`.

URLs the entity already has are not checked again (for example images copied from another car). Existing objects are not checked retroactively.

The promotion of an analysis (`promote_analyses`) compares the stored size and content type with the values declared at upload for every promoted file (analyzed, evidence-only and manual entry) → `400 uploaded_file_mismatch`; the temporary file is left to the 24 h cleanup, as for the other promotion errors.

---

## 📄 Document analysis: temporary storage and promotion

Registration documents are uploaded and analyzed **before** the car, driver or associate exists. They live in a temporary area until the person saves a section of the registration; only then do they become final `Document` rows.

### Lifecycle of an analysis (`document_analysis`)

```
uploaded ──analysis (PGZ-124)──> analyzed | rejected | failed ──section saved──> consumed
uploaded ──section saved (evidence-only types, e.g. plates)──────────────────> consumed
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

Errors keep the `{ "detail": "..." }` shape and add a stable `code` the frontend can rely on: `document_type_not_allowed`, `too_many_files`, `unsupported_content_type`, `empty_file`, `file_too_large`, `analysis_not_found`, `analysis_consumed`, `analysis_not_analyzed`, `analysis_file_missing`, `analysis_file_changed`, `analysis_duplicated`, `manual_entry_requires_owner`, `manual_entry_not_allowed`, `uploaded_file_mismatch`.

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

Rules enforced by the promotion: analyzable types need `status = analyzed`; evidence-only types are promoted from `uploaded`; manual entry (`manual_analysis_ids`) requires `OWNER` and an analysis that is `failed`, or `rejected` for any reason except `wrong_document`. Analyzed documents are saved as `valid` and verified by the caller; manual and evidence-only ones as `not_analyzed` (manual ones verified by the owner).

---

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
- Errors (`errors.py`): `503`, `429`, other `5xx`, timeouts, connection errors and invalid provider responses (a body that is not valid JSON or has an unexpected shape) → `ProviderUnavailableError` (retryable; the endpoint retries within `AI_RETRY_BUDGET_SECONDS`). Other `4xx`, requests the SDK cannot build, blocked or truncated responses, model output that is not valid JSON and unreadable PDFs → `ExtractionError` (not retryable). **The service never sleeps or retries**; the SDK runs with its default "never retry" policy.
- Call log: one line per provider call, `document_extraction_call {json}` with analysis id, declared and detected type, files, pages sent, model, attempt, duration, tokens, estimated cost and outcome. It never contains extracted values, file contents, URLs or the key.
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
   - For extraction: `document_label` (English description for the prompt), `expected_doc_type` (words of the printed title), `expiry_field` (field holding the expiry, or `null`), `default_pages` (optional), `fields` (name → generic description), `expected_fields` / `optional_fields`, `validators`, `acceptance` and `extra_instructions` (type-specific hints, kept generic).
3. If it can be uploaded in a registration flow, add it to `_REGISTRATION_CANDIDATES` in `app/documents/registry.py`.
4. Add it to the tests of `tests/unit/documents/` (registry, prompt, page strategy).

The pre-commit JSON hook reformats the definition (2-space indent, non-ASCII escaped); that is expected.

Opt-in integration test against the real API (skipped by default):

```bash
RUN_GEMINI_INTEGRATION=1 GEMINI_SAMPLE_TYPE=ine GEMINI_SAMPLE_FILES="front.jpg;back.jpg" pipenv run pytest tests/integration -q --no-cov
```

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
