import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from mangum import Mangum

import app.auth.core
import app.database.events
from app.config import CORS_ORIGINS, DEBUG, DOCS_PASSWORD, DOCS_USER, ENVIRONMENT, AppConfig
from app.config.validation import validate_ai_settings, validate_upload_settings
from app.database.core import test_connection
from app.errors import PegazzoException
from app.routers import (
    associate_router,
    auth_router,
    balance_router,
    car_insurance_policy_router,
    car_model_router,
    car_router,
    document_analysis_router,
    document_router,
    driver_router,
    garage_router,
    guarantor_router,
    health_router,
    image_router,
    insurance_router,
    user_router,
)

_serve_openapi = ENVIRONMENT == "LOCAL"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Validate the AI and upload settings and the database connection on startup."""
    validate_ai_settings()
    validate_upload_settings()
    test_connection()
    yield


app = FastAPI(
    lifespan=lifespan,
    debug=DEBUG,
    title=AppConfig.NAME,
    description=AppConfig.DESCRIPTION,
    version=AppConfig.VERSION,
    docs_url=None,
    redoc_url=None,
    openapi_url="/openapi.json" if _serve_openapi else None,
)

# --- API docs gating by environment ---

if ENVIRONMENT == "STAGING":
    security = HTTPBasic()

    def _docs_auth(cred: HTTPBasicCredentials = Depends(security)):
        """Validate HTTP Basic credentials for docs access."""
        ok_user = secrets.compare_digest(cred.username, DOCS_USER)
        ok_pass = secrets.compare_digest(cred.password, DOCS_PASSWORD)
        if not (ok_user and ok_pass):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": "Basic"},
            )

    @app.get("/docs", include_in_schema=False, dependencies=[Depends(_docs_auth)])
    async def _swagger_ui_staging():
        """Serve Swagger UI behind Basic Auth."""
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title=f"{AppConfig.NAME} - Swagger UI",
        )

    @app.get("/redoc", include_in_schema=False, dependencies=[Depends(_docs_auth)])
    async def _redoc_ui_staging():
        """Serve ReDoc behind Basic Auth."""
        return get_redoc_html(
            openapi_url="/openapi.json",
            title=f"{AppConfig.NAME} - ReDoc",
        )

    @app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(_docs_auth)])
    async def _openapi_schema_staging():
        """Serve OpenAPI schema behind Basic Auth."""
        return app.openapi()

elif ENVIRONMENT == "LOCAL":

    @app.get("/docs", include_in_schema=False)
    async def _swagger_ui_local():
        """Serve Swagger UI without auth in local dev."""
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title=f"{AppConfig.NAME} - Swagger UI",
        )

    @app.get("/redoc", include_in_schema=False)
    async def _redoc_ui_local():
        """Serve ReDoc without auth in local dev."""
        return get_redoc_html(
            openapi_url="/openapi.json",
            title=f"{AppConfig.NAME} - ReDoc",
        )


if ENVIRONMENT != "LOCAL":
    app.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


# * EXCEPTION HANDLERS * #


@app.exception_handler(PegazzoException)
async def pegazzo_exception_handler(_request, exc: PegazzoException):
    """Return { "detail": "..." }, plus a stable "code" and the extra values when the exception defines them."""
    content = {**exc.extra, "detail": exc.detail}
    if exc.code:
        content["code"] = exc.code
    return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request, exc: RequestValidationError):
    """Normalize Pydantic validation errors to { "detail": "..." }."""
    errors = exc.errors()
    messages = []
    for error in errors:
        loc = " → ".join(str(part) for part in error["loc"] if part != "body")
        messages.append(f"{loc}: {error['msg']}")
    return JSONResponse(
        status_code=422,
        content={"detail": "; ".join(messages)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request, _exc: Exception):
    """Catch-all: guarantee { "detail": "..." } for unexpected errors."""
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


@app.get("/", tags=["Root"])
def root():
    """Root endpoint."""
    return {"message": "Bienvenido a la API de Pegazzo Drivers"}


# * ROUTERS * #

app.include_router(health_router)
app.include_router(auth_router, prefix="/pegazzo")
app.include_router(user_router, prefix="/pegazzo")
app.include_router(balance_router, prefix="/pegazzo")
app.include_router(insurance_router, prefix="/pegazzo")
app.include_router(associate_router, prefix="/pegazzo")
app.include_router(car_model_router, prefix="/pegazzo")
app.include_router(car_router, prefix="/pegazzo")
app.include_router(car_insurance_policy_router, prefix="/pegazzo")
app.include_router(document_analysis_router, prefix="/pegazzo")
app.include_router(document_router, prefix="/pegazzo")
app.include_router(driver_router, prefix="/pegazzo")
app.include_router(garage_router, prefix="/pegazzo")
app.include_router(guarantor_router, prefix="/pegazzo")
app.include_router(image_router, prefix="/pegazzo")

# * HANDLERS * #

handler = Mangum(app)
