from fastapi import Depends
from fastapi_jwt_auth import AuthJWT

from app.documents.extraction import get_document_extractor
from app.documents.quality import get_quality_gate
from app.services import (
    AssociateService,
    AuthService,
    BalanceService,
    CarFolioService,
    CarInsurancePolicyService,
    CarModelService,
    CarService,
    DocumentAnalysisService,
    DocumentService,
    DriverService,
    GarageService,
    GuarantorService,
    ImageService,
    InsuranceService,
    UserService,
)
from app.services.document_analysis import AnalysisContext, entity_loader

from .repository_factory import RepositoryFactory


def build_document_analysis_service(
    repository=Depends(RepositoryFactory.document_analysis_repository),
    document_repository=Depends(RepositoryFactory.document_repository),
    car_repository=Depends(RepositoryFactory.car_repository),
    driver_repository=Depends(RepositoryFactory.driver_repository),
    guarantor_repository=Depends(RepositoryFactory.guarantor_repository),
    insurance_repository=Depends(RepositoryFactory.insurance_repository),
    extractor=Depends(get_document_extractor),
    quality_gate=Depends(get_quality_gate),
) -> DocumentAnalysisService:
    """Build the DocumentAnalysisService of a request; every repository shares the request session."""
    context = AnalysisContext(
        extractor=extractor,
        quality_gate=quality_gate,
        load_entity=entity_loader(car_repository, driver_repository, guarantor_repository),
        insurer_catalog=lambda: [(insurer.id, insurer.name) for insurer in insurance_repository.list_all()],
    )
    return DocumentAnalysisService(repository, document_repository, context)


class ServiceFactory:
    """Factory class to create service instances with dependency injection."""

    @staticmethod
    def user_service(repository=Depends(RepositoryFactory.user_repository)):
        """Provide an instance of UserService.

        Args:repository (UserRepository): An instance of UserRepository, injected via FastAPI's Depends.

        Yields:UserService: An instance of UserService initialized with the provided repository.
        """
        yield UserService(repository)

    @staticmethod
    def auth_service(authorize=Depends(AuthJWT), repository=Depends(RepositoryFactory.user_repository)):
        """Provide an instance of AuthService.

        Args:authorize (AuthJWT): An instance of AuthJWT, injected via FastAPI's Depends.

        Yields:AuthService: An instance of AuthService initialized with the provided authorize.
        """
        yield AuthService(authorize, repository)

    @staticmethod
    def balance_service(repository=Depends(RepositoryFactory.balance_repository)):
        """Provide an instance of BalaceService.

        Args:repository (BlanceRepository): An instance of BalanceRepository, injected via FastAPI's Depends.

        Yields:BalanceService: An instance of BalanceService initialized with the provided repository.
        """
        yield BalanceService(repository)

    @staticmethod
    def insurance_service(repository=Depends(RepositoryFactory.insurance_repository)):
        """Provide an instance of InsuranceService.

        Args:repository (InsuranceRepository): An instance of InsuranceRepository, injected via FastAPI's Depends.

        Yields:InsuranceService: An instance of InsuranceService initialized with the provided repository.
        """
        yield InsuranceService(repository)

    @staticmethod
    def associate_service(repository=Depends(RepositoryFactory.associate_repository)):
        """Provide an instance of AssociateService.

        Args:repository (AssociateRepository): An instance of AssociateRepository, injected via FastAPI's Depends.

        Yields:AssociateService: An instance of AssociateService initialized with the provided repository.
        """
        yield AssociateService(repository)

    @staticmethod
    def car_model_service(repository=Depends(RepositoryFactory.car_model_repository)):
        """Provide an instance of CarModelService.

        Args:repository (CarModelRepository): An instance of CarModelRepository, injected via FastAPI's Depends.

        Yields:CarModelService: An instance of CarModelService initialized with the provided repository.
        """
        yield CarModelService(repository)

    @staticmethod
    def car_folio_service(
        car_repository=Depends(RepositoryFactory.car_repository),
        car_model_repository=Depends(RepositoryFactory.car_model_repository),
    ):
        """Provide an instance of CarFolioService.

        Args:car_repository (CarRepository): An instance of CarRepository, injected via FastAPI's Depends.
        Args:car_model_repository (CarModelRepository): An instance of CarModelRepository, injected via FastAPI's Depends.

        Yields:CarFolioService: An instance of CarFolioService initialized with the provided repositories.
        """
        yield CarFolioService(car_repository, car_model_repository)

    @staticmethod
    def car_service(
        repository=Depends(RepositoryFactory.car_repository),
        analysis_service=Depends(build_document_analysis_service),
    ):
        """Provide an instance of CarService.

        The car repository and the analysis service share the request session, so a registration section and the
        promotion of its documents are one transaction.

        Yields:CarService: An instance of CarService.
        """
        yield CarService(repository, analysis_service)

    @staticmethod
    def document_service(repository=Depends(RepositoryFactory.document_repository)):
        """Provide an instance of DocumentService.

        Args:repository (DocumentRepository): An instance of DocumentRepository, injected via FastAPI's Depends.

        Yields:DocumentService: An instance of DocumentService initialized with the provided repository.
        """
        yield DocumentService(repository)

    @staticmethod
    def document_analysis_service(service=Depends(build_document_analysis_service)):
        """Provide an instance of DocumentAnalysisService.

        All repositories receive the same request session (FastAPI caches ``get_db`` per request), so a promotion
        and the section that triggers it share one transaction. The extractor and the quality gate are shared by the
        process.

        Yields:DocumentAnalysisService: An instance of DocumentAnalysisService.
        """
        yield service

    @staticmethod
    def image_service(repository=Depends(RepositoryFactory.image_repository)):
        """Provide an instance of ImageService.

        Args:repository (ImageRepository): An instance of ImageRepository, injected via FastAPI's Depends.

        Yields:ImageService: An instance of ImageService initialized with the provided repository.
        """
        yield ImageService(repository)

    @staticmethod
    def driver_service(
        repository=Depends(RepositoryFactory.driver_repository),
    ):
        """Provide an instance of DriverService."""
        yield DriverService(repository)

    @staticmethod
    def car_insurance_policy_service(
        repository=Depends(RepositoryFactory.car_insurance_policy_repository),
        car_repository=Depends(RepositoryFactory.car_repository),
    ):
        """Provide an instance of CarInsurancePolicyService."""
        yield CarInsurancePolicyService(repository, car_repository)

    @staticmethod
    def garage_service(
        repository=Depends(RepositoryFactory.garage_repository),
        driver_repository=Depends(RepositoryFactory.driver_repository),
    ):
        """Provide an instance of GarageService."""
        yield GarageService(repository, driver_repository)

    @staticmethod
    def guarantor_service(
        repository=Depends(RepositoryFactory.guarantor_repository),
        driver_repository=Depends(RepositoryFactory.driver_repository),
    ):
        """Provide an instance of GuarantorService."""
        yield GuarantorService(repository, driver_repository)
