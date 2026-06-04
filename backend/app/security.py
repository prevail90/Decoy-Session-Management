from datetime import datetime, timedelta, timezone
from base64 import urlsafe_b64encode
from hashlib import sha256
from os import getenv
from typing import Any

import pyotp
from cryptography.fernet import Fernet
from jose import JWTError, jwt
from passlib.context import CryptContext


JWT_SECRET = getenv("JWT_SECRET", "dev-secret")
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_MINUTES = int(getenv("ACCESS_TOKEN_MINUTES", "45"))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def password_hash(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return pwd_context.verify(password, hashed)


def create_access_token(subject: str, claims: dict[str, Any]) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_MINUTES)
    payload = {"sub": subject, "exp": expires, **claims}
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except JWTError:
        return None


def verify_totp(secret: str | None, code: str | None) -> bool:
    if not secret:
        return True
    if not code:
        return False
    return pyotp.TOTP(secret).verify(code, valid_window=1)


def _fernet_key() -> bytes:
    configured = getenv("FIELD_ENCRYPTION_KEY")
    if configured:
        return configured.encode()
    seed = getenv("FIELD_ENCRYPTION_SECRET", JWT_SECRET)
    digest = sha256(seed.encode()).digest()
    return urlsafe_b64encode(digest)


fernet = Fernet(_fernet_key())


def encrypt_text(value: str | None) -> str:
    if not value:
        return ""
    return fernet.encrypt(value.encode()).decode()


def decrypt_text(value: str | None) -> str:
    if not value:
        return ""
    return fernet.decrypt(value.encode()).decode()
