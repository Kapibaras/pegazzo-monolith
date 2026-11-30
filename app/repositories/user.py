from app.errors.database import DBOperationError
from app.models.document import Document
from app.models.users import Role, User
from app.utils.logging_config import logger

from .abstract import DBRepository


class UserRepository(DBRepository):
    """User repository class."""

    def get_role_by_name(self, role_name: str) -> Role:
        """Retrieve a role by its name.

        Args: role_name (str): The name of the role to retrieve.
        """
        return self.db.query(Role).filter_by(name=role_name).first()

    def get_by_username(self, username: str):
        """Retrieve a user by their username.

        Args: username (str): The username of the user to retrieve.
        """
        return self.db.query(User).filter(User.username == username).first()

    def get_all_users(self, role_id: int | None = None):
        """Retrieve all users, optionally filtered by role ID.

        Args: role_id (int, optional): The ID of the role to filter by. Defaults to None.
        """
        query = self.db.query(User)
        if role_id is not None:
            query = query.filter(User.role_id == role_id)
        return query.all()

    def create_user(self, user: User):
        """Create a new user in the database.

        Args: user (User): The user object to create.
        """
        try:
            self.db.add(user)
            self.db.commit()
            self.db.refresh(user)
        except Exception as ex:
            self.db.rollback()
            logger.error(f"Error creating user {user.username} due to: {ex}")
            raise DBOperationError("Error creating user in the database") from ex

        return self.get_by_username(user.username)

    def update_user(self, user: User):
        """Update an existing user in the database.

        Args: user (User): The user object to update.
        """
        try:
            self.db.commit()
            self.db.refresh(user)
        except Exception as ex:
            self.db.rollback()
            logger.error(f"Error updating user {user.username} due to: {ex}")
            raise DBOperationError("Error updating user in the database") from ex

        return self.get_by_username(user.username)

    def has_verified_documents(self, username: str) -> bool:
        """Return whether the user verified at least one document."""
        return self.db.query(Document.id).filter(Document.verified_by == username).first() is not None

    def delete_user(self, user: User):
        """Delete an existing user from the database.

        Args:user (User): The user object to delete.
        """
        try:
            self.db.delete(user)
            self.db.commit()
        except Exception as ex:
            self.db.rollback()
            logger.error(f"Error deleting user {user.username} due to: {ex}")
            raise DBOperationError("Error deleting user in the database") from ex
