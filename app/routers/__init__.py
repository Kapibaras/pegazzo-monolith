from .associate import router as associate_router
from .auth import router as auth_router
from .balance import router as balance_router
from .car import router as car_router
from .car_insurance_policy import router as car_insurance_policy_router
from .car_model import router as car_model_router
from .document import router as document_router
from .document_analysis import router as document_analysis_router
from .driver import router as driver_router
from .garage import router as garage_router
from .guarantor import router as guarantor_router
from .health import router as health_router
from .image import router as image_router
from .insurance import router as insurance_router
from .user import router as user_router

__all__ = [
    "associate_router",
    "auth_router",
    "balance_router",
    "car_insurance_policy_router",
    "car_model_router",
    "car_router",
    "document_analysis_router",
    "document_router",
    "driver_router",
    "garage_router",
    "guarantor_router",
    "health_router",
    "image_router",
    "insurance_router",
    "user_router",
]
