"""JWT token provider and password hashing.

JWT provider (HS256, claims: userId/role/companyId/sub=email)
and Spring Security BCryptPasswordEncoder for cross-compatible password hashes.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import bcrypt
import jwt
from jwt import InvalidTokenError

from src.config import settings

ALGORITHM = "HS256"
MIN_SECRET_BYTES = 32

KNOWN_WEAK_SECRETS = {
    "k9L3x8NpQ2rT6vYwZ7aBcDeFgHiJkLmNoPqRsTuVwXyZ",
    "smarthr-secret-key-change-in-production",
    "YOUR_JWT_SECRET_KEY_CHANGE_THIS_TO_A_LONG_RANDOM_STRING",
    "your_secure_jwt_secret_key_min_32_chars",
}


def validate_secret() -> None:
    """Fail-closed JWT secret validation."""
    secret = settings.jwt_secret
    if not secret or not secret.strip():
        raise RuntimeError(
            "JWT secret not configured: set JWT_SECRET to a random string of at least 32 bytes."
        )
    if secret.strip() in KNOWN_WEAK_SECRETS:
        raise RuntimeError(
            "Detected known weak/default JWT secret. Set JWT_SECRET to a unique random string."
        )
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise RuntimeError(
            f"JWT secret too short ({len(secret.encode('utf-8'))} bytes, need {MIN_SECRET_BYTES})."
        )


def create_access_token(email: str, user_id: int, role: str, company_id: Optional[int]) -> str:
    """Generate a JWT (HS256, claims: userId/role/companyId/sub=email)."""
    now = datetime.now(timezone.utc)
    payload = {
        "userId": user_id,
        "role": role,
        "companyId": company_id,
        "sub": email,
        "iat": now,
        "exp": now + timedelta(seconds=settings.jwt_expiration_seconds),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT. Raises InvalidTokenError on failure."""
    return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])


def extract_token_claims(token: str) -> Optional[dict[str, Any]]:
    """Safe wrapper: returns claims or None (never raises)."""
    try:
        return decode_token(token)
    except InvalidTokenError:
        return None


def hash_password(password: str) -> str:
    """BCrypt hash."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Verify a plain password against a BCrypt hash."""
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False
