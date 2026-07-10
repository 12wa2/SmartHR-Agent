"""FastAPI auth dependencies: token extraction, user lookup, role enforcement.

JWT auth (header-first, cookie fallback) and
Spring Security @PreAuthorize role checks.
"""

from typing import Optional

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.security import extract_token_claims
from src.db.database import get_db
from src.db.models import User
from src.response import UnifiedError


class CurrentUser:
    """Carries the same fields (userId/role/companyId/email)."""

    __slots__ = ("user_id", "email", "role", "company_id")

    def __init__(self, user_id: int, email: str, role: str, company_id: Optional[int]):
        self.user_id = user_id
        self.email = email
        self.role = role or "USER"
        self.company_id = company_id


def _extract_token(request: Request, authorization: Optional[str]) -> Optional[str]:
    """Header Bearer first, then jwt cookie."""
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:]
    cookie_token = request.cookies.get("jwt")
    if cookie_token:
        return cookie_token
    return None


async def get_current_user(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
) -> CurrentUser:
    token = _extract_token(request, authorization)
    if not token:
        raise UnifiedError("Not authenticated", code=401)

    claims = extract_token_claims(token)
    if not claims:
        raise UnifiedError("Invalid or expired token", code=401)

    email = claims.get("sub")
    if not email:
        raise UnifiedError("Invalid token payload", code=401)

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        raise UnifiedError("User account not found", code=401)

    return CurrentUser(
        user_id=user.id,
        email=user.email,
        role=user.role or "USER",
        company_id=user.company_id,
    )


def require_role(*roles: str):
    """Dependency factory for role-based access control."""

    allowed = {r.upper() for r in roles}

    async def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role.upper() not in allowed:
            raise UnifiedError("Insufficient permissions", code=403)
        return user

    return checker
