import base64
import hashlib

from cryptography.fernet import Fernet

from app.config import Settings


def secret_key(settings: Settings) -> bytes:
    digest = hashlib.sha256(settings.jwt_secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def encrypt_secret(value: str, settings: Settings) -> str:
    return Fernet(secret_key(settings)).encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_secret(value_ciphertext: str, settings: Settings) -> str:
    return Fernet(secret_key(settings)).decrypt(value_ciphertext.encode("utf-8")).decode("utf-8")
