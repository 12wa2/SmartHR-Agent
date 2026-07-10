"""Auth API: register / login / logout / me.

Auth API (register / login / logout / me):
- BCrypt password hashing (cross-compatible)
- JWT in HttpOnly cookie + Authorization header
- Self-registration role whitelist (HR/INTERVIEWER only, ADMIN blocked)
"""

from typing import Optional

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, get_current_user
from src.auth.security import create_access_token, hash_password, verify_password
from src.db.database import get_db
from src.db.models import Company, User
from src.response import UnifiedError, success

router = APIRouter(prefix="/api/auth", tags=["Auth"])

SELF_SERVICE_ROLES = {"HR", "INTERVIEWER"}
DEFAULT_ROLE = "HR"


class RegisterRequest(BaseModel):
    email: str
    password: str
    name: Optional[str] = None
    role: Optional[str] = None
    companyId: Optional[int] = None
    companyName: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str


def _resolve_role(requested_role: Optional[str]) -> str:
    if not requested_role:
        return DEFAULT_ROLE
    normalized = requested_role.strip().upper()
    return normalized if normalized in SELF_SERVICE_ROLES else DEFAULT_ROLE


def _set_jwt_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key="jwt",
        value=token,
        httponly=True,
        secure=False,
        path="/",
        max_age=86400,
    )


def _auth_response(user: User, token: str) -> dict:
    return {
        "token": token,
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "userId": user.id,
        "companyId": user.company_id,
    }


@router.post("/register")
async def register(request: RegisterRequest, response: Response, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(User).where(User.email == request.email))
    if existing.scalar_one_or_none() is not None:
        raise UnifiedError("Email already exists", code=400)

    company_id = request.companyId
    if company_id is None and request.companyName and request.companyName.strip():
        result = await db.execute(select(Company).where(Company.name == request.companyName))
        company = result.scalar_one_or_none()
        if company is None:
            company = Company(name=request.companyName)
            db.add(company)
            await db.flush()
            company_id = company.id
        else:
            company_id = company.id

    user = User(
        email=request.email,
        password=hash_password(request.password),
        name=request.name,
        role=_resolve_role(request.role),
        company_id=company_id,
    )
    db.add(user)
    await db.flush()

    token = create_access_token(user.email, user.id, user.role, user.company_id)
    _set_jwt_cookie(response, token)
    return success(_auth_response(user, token), "Register successful")


@router.post("/login")
async def login(request: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.email == request.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(request.password, user.password):
        raise UnifiedError("Invalid email or password", code=401)

    token = create_access_token(user.email, user.id, user.role, user.company_id)
    _set_jwt_cookie(response, token)
    return success(_auth_response(user, token), "Login successful")


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie(key="jwt", path="/")
    return success(None, "Logged out successfully")


@router.get("/me")
async def get_me(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(User).where(User.id == user.user_id))
    db_user = result.scalar_one_or_none()
    if db_user is None:
        raise UnifiedError("User not found", code=404)
    return success({
        "id": db_user.id,
        "email": db_user.email,
        "name": db_user.name,
        "role": db_user.role,
        "companyId": db_user.company_id,
        "createdAt": db_user.created_at.isoformat() if db_user.created_at else None,
    })
