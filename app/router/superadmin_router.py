from fastapi import APIRouter, Depends,BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.schemas.superadmin_schema import BulkDeleteOrganization, SetPasswordRequest, SuperAdminLogin, OrganizationCreate
from app.services.superadmin_services import *
from app.core.role_guards import superadmin_only
from fastapi import Request

router = APIRouter(prefix="/super", tags=["Super Admin"])

#  1. LOGIN
@router.post("/login")
async def login(payload: SuperAdminLogin, db: AsyncSession = Depends(get_db)):
    return await superadmin_login(db, payload.email, payload.password)

#  2. LOGOUT (Frontend only token remove)
@router.post("/logout")
async def logout():
    return {"message": "Logout successful"}



@router.post("/create-organization", dependencies=[Depends(superadmin_only)])
async def create_org(
    payload: OrganizationCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    superadmin_payload = Depends(superadmin_only)
):
    return await create_organization(
        db,
        payload,
        superadmin_payload,
        background_tasks
    )


@router.get("/verify-email")
async def verify_email(token: str, db: AsyncSession = Depends(get_db)):
    return await verify_email_service(db, token)

@router.post("/set-password")
async def set_password(data: SetPasswordRequest, db: AsyncSession = Depends(get_db)):
    return await set_password_service(db, data.token, data.password, data.confirm_password)

@router.put("/edit-organization",dependencies=[Depends(superadmin_only)])
async def edit_org(
    payload: List[OrganizationUpdate],
    db: AsyncSession = Depends(get_db),
    superadmin_payload = Depends(superadmin_only)
):
    return await edit_organization(
        db,
        payload,
        superadmin_payload
    )

#  4. ENABLE / DISABLE ORG LOGIN
@router.patch("/toggle-organization/{org_id}", dependencies=[Depends(superadmin_only)])
async def toggle_org(org_id: int, db: AsyncSession = Depends(get_db)):
    return await toggle_organization(db, org_id)


@router.delete("/delete-organization", dependencies=[Depends(superadmin_only)])
async def delete_org(payload: BulkDeleteOrganization,background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)):
    await delete_organization(db,payload.org_ids, background_tasks=background_tasks)
    return {"status": True,"message": "Organization deleted successfully and notification email has been sent."
}

#  6. ORGANIZATION DETAILS
@router.get("/organization/{org_id}", dependencies=[Depends(superadmin_only)])
async def org_details(org_id: int, db: AsyncSession = Depends(get_db)):
    return await get_org_details(db, org_id)

@router.get("/organization-list", dependencies=[Depends(superadmin_only)])
async def organization_list(
    request: Request,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
    superadmin_payload = Depends(superadmin_only)
):

    result = await get_organization_list(db,superadmin_payload,page,page_size)

    return {
        "status": "success",
        "data": result
    }