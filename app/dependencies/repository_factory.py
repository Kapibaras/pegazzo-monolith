from fastapi import Depends

from app.database import get_db
from app.repositories import (
    AssociateRepository,
    BalanceRepository,
    CarInsurancePolicyRepository,
    CarModelRepository,
    CarRepository,
    DocumentAnalysisRepository,
    DocumentRepository,
    DriverRepository,
    GarageRepository,
    GuarantorRepository,
    ImageRepository,
    InsuranceRepository,
    UserRepository,
)


class RepositoryFactory:
    """Factory class to provide repository instances with dependency injection."""

    @staticmethod
    def user_repository(db_session=Depends(get_db)):
        """Provide an instance of UserRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:UserRepository: An instance of UserRepository initialized with the provided database session.
        """

        yield UserRepository(db_session)

    @staticmethod
    def balance_repository(db_session=Depends(get_db)):
        """Provide an instance of BalanceRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:BalanceRepository: An instance of BalanceRepository initialized with the provided database session.
        """

        yield BalanceRepository(db_session)

    @staticmethod
    def insurance_repository(db_session=Depends(get_db)):
        """Provide an instance of InsuranceRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:InsuranceRepository: An instance of InsuranceRepository initialized with the provided database session.
        """

        yield InsuranceRepository(db_session)

    @staticmethod
    def associate_repository(db_session=Depends(get_db)):
        """Provide an instance of AssociateRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:AssociateRepository: An instance of AssociateRepository initialized with the provided database session.
        """

        yield AssociateRepository(db_session)

    @staticmethod
    def car_repository(db_session=Depends(get_db)):
        """Provide an instance of CarRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:CarRepository: An instance of CarRepository initialized with the provided database session.
        """

        yield CarRepository(db_session)

    @staticmethod
    def document_analysis_repository(db_session=Depends(get_db)):
        """Provide an instance of DocumentAnalysisRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:DocumentAnalysisRepository: An instance of DocumentAnalysisRepository with the request session.
        """
        yield DocumentAnalysisRepository(db_session)

    @staticmethod
    def document_repository(db_session=Depends(get_db)):
        """Provide an instance of DocumentRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:DocumentRepository: An instance of DocumentRepository initialized with the provided database session.
        """

        yield DocumentRepository(db_session)

    @staticmethod
    def car_model_repository(db_session=Depends(get_db)):
        """Provide an instance of CarModelRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:CarModelRepository: An instance of CarModelRepository initialized with the provided database session.
        """

        yield CarModelRepository(db_session)

    @staticmethod
    def image_repository(db_session=Depends(get_db)):
        """Provide an instance of ImageRepository.

        Args:db_session (Session): The database session, injected via FastAPI's Depends.

        Yields:ImageRepository: An instance of ImageRepository initialized with the provided database session.
        """

        yield ImageRepository(db_session)

    @staticmethod
    def driver_repository(db_session=Depends(get_db)):
        """Provide an instance of DriverRepository."""
        yield DriverRepository(db_session)

    @staticmethod
    def car_insurance_policy_repository(db_session=Depends(get_db)):
        """Provide an instance of CarInsurancePolicyRepository."""
        yield CarInsurancePolicyRepository(db_session)

    @staticmethod
    def garage_repository(db_session=Depends(get_db)):
        """Provide an instance of GarageRepository."""
        yield GarageRepository(db_session)

    @staticmethod
    def guarantor_repository(db_session=Depends(get_db)):
        """Provide an instance of GuarantorRepository."""
        yield GuarantorRepository(db_session)
