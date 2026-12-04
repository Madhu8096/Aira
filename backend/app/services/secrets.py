"""Secrets service using Windows Credential Manager / keyring."""

import logging
from typing import Optional
import uuid
import keyring
from keyring.errors import KeyringError

logger = logging.getLogger("aira.services.secrets")

SERVICE_NAME = "AiraAI_Local_Secrets"


class SecretsServiceError(RuntimeError):
    """Raised when secure credential storage fails or is unavailable."""
    pass


class SecretsService:
    """Secure credential management service backed by OS credential storage.

    Never logs secret values. Stored secrets are referenced in SQLite by an opaque
    key reference tag (e.g. 'aira_sec_<UUID>').
    """

    def __init__(self, service_name: str = SERVICE_NAME):
        self.service_name = service_name

    def store_secret(self, secret_value: str, existing_ref: Optional[str] = None) -> str:
        """Store secret in OS credential store and return an opaque reference tag.

        Args:
            secret_value: The sensitive string to store.
            existing_ref: Optional reference tag to overwrite.

        Returns:
            Opaque secret reference tag string.

        Raises:
            SecretsServiceError: If secret cannot be stored.
        """
        if not secret_value:
            raise ValueError("Secret value cannot be empty")

        ref_tag = existing_ref or f"aira_sec_{uuid.uuid4().hex}"

        try:
            keyring.set_password(self.service_name, ref_tag, secret_value)
            logger.info("Stored secure secret reference '%s'", ref_tag)
            return ref_tag
        except (KeyringError, Exception) as exc:
            logger.error("Failed to store secret in credential manager for ref '%s': %s", ref_tag, exc)
            raise SecretsServiceError("OS credential store unavailable or access denied") from exc

    def get_secret(self, ref_tag: str) -> Optional[str]:
        """Retrieve a secret by reference tag from OS credential store.

        Returns None if not found. Never logs secret contents.
        """
        if not ref_tag:
            return None

        try:
            return keyring.get_password(self.service_name, ref_tag)
        except (KeyringError, Exception) as exc:
            logger.error("Failed to retrieve secret for ref '%s': %s", ref_tag, exc)
            raise SecretsServiceError("OS credential store unavailable or access denied") from exc

    def delete_secret(self, ref_tag: str) -> bool:
        """Delete a secret by reference tag."""
        if not ref_tag:
            return False

        try:
            keyring.delete_password(self.service_name, ref_tag)
            logger.info("Deleted secure secret reference '%s'", ref_tag)
            return True
        except (KeyringError, Exception) as exc:
            logger.warning("Could not delete secret ref '%s' from keyring: %s", ref_tag, exc)
            return False
