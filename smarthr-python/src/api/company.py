"""Company CRUD API.

Company CRUD API:
- POST: ADMIN only
- GET list/detail: authenticated
- PUT: authenticated + permission check (ADMIN or own company)
- DELETE: ADMIN only
"""

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.dependencies import CurrentUser, get_current_user, require_role
from src.db.database import get_db
from src.db.models import Company
from src.response import UnifiedError, success

router = APIRouter(prefix="/api/companies", tags=["Company"])


class CompanyRequest(BaseModel):
    name: str
    industry: Optional[str] = None
    description: Optional[str] = None


def _company_dict(company: Company) -> dict:
    return {
        "id": company.id,
        "name": company.name,
        "industry": company.industry,
        "description": company.description,
        "createdAt": company.created_at.isoformat() if company.created_at else None,
    }


@router.post("")
async def create_company(
    request: CompanyRequest,
    user: CurrentUser = Depends(require_role("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    company = Company(name=request.name, industry=request.industry, description=request.description)
    db.add(company)
    await db.flush()
    await db.refresh(company)
    return success(_company_dict(company))


@router.get("/{company_id}")
async def get_company(
    company_id: int,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    company = await db.get(Company, company_id)
    if company is None:
        raise UnifiedError("Company not found", code=404)
    return success(_company_dict(company))


@router.get("")
async def list_companies(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Company).order_by(Company.id))
    companies = result.scalars().all()
    return success([_company_dict(c) for c in companies])


@router.put("/{company_id}")
async def update_company(
    company_id: int,
    request: CompanyRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.role.upper() != "ADMIN":
        if user.company_id is None or user.company_id != company_id:
            raise UnifiedError("Can only update your own company info", code=403)

    company = await db.get(Company, company_id)
    if company is None:
        raise UnifiedError("Company not found", code=404)

    company.name = request.name
    company.industry = request.industry
    company.description = request.description
    await db.flush()
    return success(_company_dict(company))


@router.delete("/{company_id}")
async def delete_company(
    company_id: int,
    user: CurrentUser = Depends(require_role("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    company = await db.get(Company, company_id)
    if company is None:
        raise UnifiedError("Company not found", code=404)
    await db.delete(company)
    await db.flush()
    return success(None, "Company deleted successfully")
