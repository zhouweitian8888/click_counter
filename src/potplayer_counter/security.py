from __future__ import annotations

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.fernet import Fernet, InvalidToken
from dataclasses import dataclass
from hmac import compare_digest
import base64
import secrets


def _derive_bytes(password: str, salt: bytes) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1)
    return kdf.derive(password.encode("utf-8"))


def derive_password_hash(password: str, salt: bytes) -> str:
    return base64.b64encode(_derive_bytes(password, salt)).decode("ascii")


def verify_password(password: str, salt_b64: str, expected_hash_b64: str) -> bool:
    salt = base64.b64decode(salt_b64.encode("ascii"))
    actual = derive_password_hash(password, salt)
    return compare_digest(actual, expected_hash_b64)


def derive_fernet(password: str, salt: bytes) -> Fernet:
    key = base64.urlsafe_b64encode(_derive_bytes(password, salt))
    return Fernet(key)


def encrypt_blob(password: str, salt: bytes, plaintext: bytes) -> str:
    return derive_fernet(password, salt).encrypt(plaintext).decode("ascii")


def decrypt_blob(password: str, salt: bytes, ciphertext: str) -> bytes:
    try:
        return derive_fernet(password, salt).decrypt(ciphertext.encode("ascii"))
    except InvalidToken as exc:
        raise ValueError("密码不正确或记录文件已损坏") from exc


def random_salt() -> bytes:
    return secrets.token_bytes(16)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


@dataclass(slots=True)
class PasswordMaterial:
    salt_b64: str
    password_hash_b64: str

    @classmethod
    def from_password(cls, password: str) -> "PasswordMaterial":
        salt = random_salt()
        return cls(
            salt_b64=base64.b64encode(salt).decode("ascii"),
            password_hash_b64=derive_password_hash(password, salt),
        )
