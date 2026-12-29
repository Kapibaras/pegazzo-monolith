from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.car import Car
from app.models.driver import Driver


def image_in_use(db: Session, url: str) -> bool:
    """Return True if any car or driver, soft-deleted ones included, still references the image URL."""
    car = db.query(Car.id).filter(or_(Car.agency_image == url, Car.photos.any(url))).first()
    if car is not None:
        return True
    return db.query(Driver.id).filter(Driver.photo == url).first() is not None
