"""PII encryption utilities"""
import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from shared.config import get_settings


class PIIEncryption:
    """Handles PII encryption at rest"""

    _instance: Optional["PIIEncryption"] = None

    def __init__(self, encryption_key: Optional[str] = None):
        """Initialize encryption with key from settings or provided key"""
        if encryption_key is None:
            settings = get_settings()
            if settings.encryption_key:
                encryption_key = settings.encryption_key.get_secret_value()
            else:
                # Generate a key for development (not for production!)
                encryption_key = Fernet.generate_key().decode()

        # If key is not already a valid Fernet key, derive one
        if len(encryption_key) != 44 or not self._is_valid_fernet_key(encryption_key):
            encryption_key = self._derive_key(encryption_key)

        self.fernet = Fernet(encryption_key.encode() if isinstance(encryption_key, str) else encryption_key)

    @staticmethod
    def _is_valid_fernet_key(key: str) -> bool:
        """Check if string is a valid Fernet key"""
        try:
            Fernet(key.encode())
            return True
        except Exception:
            return False

    @staticmethod
    def _derive_key(password: str, salt: bytes = b"voiceai_salt_v1") -> str:
        """Derive a Fernet key from a password"""
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=480000,
        )
        key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
        return key.decode()

    def encrypt(self, plaintext: str) -> bytes:
        """Encrypt a string and return bytes"""
        if not plaintext:
            return b""
        return self.fernet.encrypt(plaintext.encode())

    def decrypt(self, ciphertext: bytes) -> str:
        """Decrypt bytes and return string"""
        if not ciphertext:
            return ""
        return self.fernet.decrypt(ciphertext).decode()

    @staticmethod
    def hash_for_lookup(value: str) -> str:
        """Create deterministic hash for deduplication without storing PII"""
        return hashlib.sha256(value.encode()).hexdigest()

    @classmethod
    def get_instance(cls) -> "PIIEncryption":
        """Get singleton instance"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance


def encrypt_pii(plaintext: str) -> bytes:
    """Convenience function to encrypt PII"""
    return PIIEncryption.get_instance().encrypt(plaintext)


def decrypt_pii(ciphertext: bytes) -> str:
    """Convenience function to decrypt PII"""
    return PIIEncryption.get_instance().decrypt(ciphertext)


def hash_pii(value: str) -> str:
    """Convenience function to hash PII for lookup"""
    return PIIEncryption.hash_for_lookup(value)
