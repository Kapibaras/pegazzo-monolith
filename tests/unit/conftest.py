from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import app.database.events
from app.dependencies import RepositoryFactory
from app.enum.auth import Role
from app.main import app
from app.models.users import User
from app.storage import r2
from app.storage.r2 import StoredObject
from tests.mocks import (
    AssociateRepositoryMock,
    BalanceRepositoryMock,
    CarInsurancePolicyRepositoryMock,
    CarModelRepositoryMock,
    CarRepositoryMock,
    DocumentAnalysisRepositoryMock,
    DocumentRepositoryMock,
    DriverRepositoryMock,
    GarageRepositoryMock,
    GuarantorRepositoryMock,
    ImageRepositoryMock,
    InsuranceRepositoryMock,
    UserRepositoryMock,
)
from tests.unit.sqlite_session import analysis_db  # noqa: F401 - shared fixture

PROMOTION_ETAG = '"etag-promoted"'

IMAGES_PUBLIC_URL = "https://pub.example.com"

user_repo_mock = UserRepositoryMock()
_initial_user = user_repo_mock.users[0]

balance_repo_mock = BalanceRepositoryMock()
insurance_repo_mock = InsuranceRepositoryMock()
associate_repo_mock = AssociateRepositoryMock()
car_repo_mock = CarRepositoryMock()
car_insurance_policy_repo_mock = CarInsurancePolicyRepositoryMock(car_repo_mock)
car_model_repo_mock = CarModelRepositoryMock()
document_repo_mock = DocumentRepositoryMock()
document_analysis_repo_mock = DocumentAnalysisRepositoryMock()
driver_repo_mock = DriverRepositoryMock()
guarantor_repo_mock = GuarantorRepositoryMock()
garage_repo_mock = GarageRepositoryMock()
driver_repo_mock.guarantor_repo = guarantor_repo_mock
car_repo_mock.document_repo = document_repo_mock
image_repo_mock = ImageRepositoryMock()


@pytest.fixture(autouse=True)
def disable_metrics_listener(monkeypatch):
    monkeypatch.setattr(
        "app.database.events.transaction_metrics_after_flush",
        lambda *_args, **_kwargs: None,
    )


class MemoryBreaker:
    """In-memory provider breaker."""

    def __init__(self):
        self.opened = False
        self.reasons = []

    async def is_open(self):
        return self.opened

    async def trip(self, reason):
        self.opened = True
        self.reasons.append(reason)


@pytest.fixture(autouse=True)
def breaker():
    memory = MemoryBreaker()
    with patch("app.documents.extraction.retry.provider_breaker", return_value=memory):
        yield memory


@pytest.fixture(autouse=True)
def reset_r2_client():
    r2.build_client.cache_clear()
    yield
    r2.build_client.cache_clear()


@pytest.fixture(autouse=True)
def reset_state():
    user_repo_mock.users = [_initial_user]
    balance_repo_mock.reset()
    insurance_repo_mock.reset()
    associate_repo_mock.reset()
    car_repo_mock.reset()
    car_insurance_policy_repo_mock.reset()
    car_model_repo_mock.reset()
    document_repo_mock.reset()
    document_analysis_repo_mock.reset()
    driver_repo_mock.reset()
    guarantor_repo_mock.reset()
    garage_repo_mock.reset()
    image_repo_mock.reset()
    yield
    user_repo_mock.users = [_initial_user]
    balance_repo_mock.reset()
    insurance_repo_mock.reset()
    associate_repo_mock.reset()
    car_repo_mock.reset()
    car_insurance_policy_repo_mock.reset()
    car_model_repo_mock.reset()
    document_repo_mock.reset()
    document_analysis_repo_mock.reset()
    driver_repo_mock.reset()
    guarantor_repo_mock.reset()
    garage_repo_mock.reset()
    image_repo_mock.reset()


def _dependency_overrides():
    return {
        RepositoryFactory.user_repository: lambda: user_repo_mock,
        RepositoryFactory.balance_repository: lambda: balance_repo_mock,
        RepositoryFactory.insurance_repository: lambda: insurance_repo_mock,
        RepositoryFactory.associate_repository: lambda: associate_repo_mock,
        RepositoryFactory.car_repository: lambda: car_repo_mock,
        RepositoryFactory.car_insurance_policy_repository: lambda: car_insurance_policy_repo_mock,
        RepositoryFactory.car_model_repository: lambda: car_model_repo_mock,
        RepositoryFactory.document_repository: lambda: document_repo_mock,
        RepositoryFactory.document_analysis_repository: lambda: document_analysis_repo_mock,
        RepositoryFactory.driver_repository: lambda: driver_repo_mock,
        RepositoryFactory.guarantor_repository: lambda: guarantor_repo_mock,
        RepositoryFactory.garage_repository: lambda: garage_repo_mock,
        RepositoryFactory.image_repository: lambda: image_repo_mock,
    }


def _attach_repos(client):
    client.balance_repo = balance_repo_mock
    client.user_repo = user_repo_mock
    client.insurance_repo = insurance_repo_mock
    client.associate_repo = associate_repo_mock
    client.car_repo = car_repo_mock
    client.policy_repo = car_insurance_policy_repo_mock
    client.car_model_repo = car_model_repo_mock
    client.document_repo = document_repo_mock
    client.document_analysis_repo = document_analysis_repo_mock
    client.driver_repo = driver_repo_mock
    client.guarantor_repo = guarantor_repo_mock
    client.garage_repo = garage_repo_mock
    client.image_repo = image_repo_mock


@pytest.fixture
def client():
    """Client without JWT authentication."""
    app.dependency_overrides = _dependency_overrides()
    c = TestClient(app)
    _attach_repos(c)
    return c


@pytest.fixture
def authorized_client():
    """Client with valid JWT cookie for role 'owner'."""
    app.dependency_overrides = _dependency_overrides()

    c = TestClient(app)
    _attach_repos(c)

    with patch("app.utils.auth.AuthUtils.verify_password", return_value=True):
        response = c.post(
            "/pegazzo/internal/auth/login",
            json={"username": "testuser", "password": "password123", "role": Role.OWNER},
        )

    c.cookies.set("access_token_cookie", response.cookies.get("access_token_cookie"))
    c.cookies.set("refresh_token_cookie", response.cookies.get("refresh_token_cookie"))
    c.headers.update(
        {
            "X-CSRF-ACCESS": response.cookies.get("csrf_access_token"),
            "X-CSRF-REFRESH": response.cookies.get("csrf_refresh_token"),
        },
    )

    return c


@pytest.fixture
def employee_authorized_client():
    """Client with valid JWT cookie for role 'empleado'."""
    app.dependency_overrides = _dependency_overrides()

    employee_user = User(
        username="employeeuser",
        name="Employee",
        surnames="User",
        password="hashed_password",
        role_id=3,
        role=user_repo_mock.roles["empleado"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    user_repo_mock.users.append(employee_user)

    c = TestClient(app)
    _attach_repos(c)

    with patch("app.utils.auth.AuthUtils.verify_password", return_value=True):
        response = c.post(
            "/pegazzo/internal/auth/login",
            json={"username": "employeeuser", "password": "password123"},
        )

    c.cookies.set("access_token_cookie", response.cookies.get("access_token_cookie"))
    c.cookies.set("refresh_token_cookie", response.cookies.get("refresh_token_cookie"))
    c.headers.update(
        {
            "X-CSRF-ACCESS": response.cookies.get("csrf_access_token"),
            "X-CSRF-REFRESH": response.cookies.get("csrf_refresh_token"),
        },
    )

    return c


@pytest.fixture
def admin_authorized_client():
    """Client with valid JWT cookie for role 'admin'."""
    app.dependency_overrides = _dependency_overrides()

    admin_user = User(
        username="adminuser",
        name="Admin",
        surnames="User",
        password="hashed_password",
        role_id=2,
        role=user_repo_mock.roles["administrador"],
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    user_repo_mock.users.append(admin_user)

    c = TestClient(app)
    _attach_repos(c)

    with patch("app.utils.auth.AuthUtils.verify_password", return_value=True):
        response = c.post(
            "/pegazzo/internal/auth/login",
            json={"username": "adminuser", "password": "password123"},
        )

    c.cookies.set("access_token_cookie", response.cookies.get("access_token_cookie"))
    c.cookies.set("refresh_token_cookie", response.cookies.get("refresh_token_cookie"))
    c.headers.update(
        {
            "X-CSRF-ACCESS": response.cookies.get("csrf_access_token"),
            "X-CSRF-REFRESH": response.cookies.get("csrf_refresh_token"),
        },
    )

    return c


@pytest.fixture
def stored_uploads(monkeypatch):
    storage = MagicMock()
    storage.head_document.return_value = StoredObject(size=1024, content_type="application/pdf")
    storage.head_image.return_value = StoredObject(size=1024, content_type="image/jpeg")
    monkeypatch.setattr(r2.R2, "PUBLIC_URL", IMAGES_PUBLIC_URL)
    for name in ("head_document", "head_image", "delete_document", "delete_image"):
        monkeypatch.setattr(r2, name, getattr(storage, name))
    return storage


@pytest.fixture
def promotion_storage():
    with (
        patch("app.services.document_analysis.r2.head_document") as head,
        patch("app.services.document_analysis.r2.copy_document") as copy,
        patch("app.services.document_analysis.r2.delete_documents_best_effort") as delete,
    ):
        head.return_value = StoredObject(size=10, content_type="image/jpeg", etag=PROMOTION_ETAG)
        yield {"head": head, "copy": copy, "delete": delete}
