from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends
from app.schemas.superadmin_schema import SetPasswordRequest
from app.services.superadmin_services import set_password_service
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.schemas.organization_schema import AdminCreate,CustomerCreate, CustomerUpdateSchema, DeleteAdmin, DeleteCustomer,OrganizationLogin,AdminBulkUpdate
from app.services.organization_services import *
from app.core.role_guards import organization_only
from app.services. organization_services import update_customer_by_org,bulk_update_admins_by_org
router = APIRouter(prefix="/organization", tags=["Organization Auth"])

@router.post("/login")
async def organization_login(payload: OrganizationLogin, db: AsyncSession = Depends(get_db)):
    return await organization_login_service(db, payload.email, payload.password,payload.role)

@router.post("/logout")
async def logout(): 
    return {"message": "Logout successful"}


org_admin_router  = APIRouter(prefix="/org/admin", tags=["Organization Admin"])

#  CREATE ADMIN
@org_admin_router .post("/create", dependencies=[Depends(organization_only)])
async def create_admin(payload: AdminCreate,background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db), org_payload=Depends(organization_only)):
    return await create_admin_by_org(db, payload, org_payload,background_tasks=background_tasks)

@org_admin_router.get("/verify-email")
async def verify_email(token: str, db: AsyncSession = Depends(get_db)):
    return await verify_email_service_admin(db, token)

@org_admin_router.post("/set-password")
async def set_admin_password(data: SetPasswordRequest, db: AsyncSession = Depends(get_db)):
    return await set_password_service(db, data.token, data.password,data.confirm_password)

#  ADMIN LIST
@org_admin_router .get("/list", dependencies=[Depends(organization_only)])
async def admin_list(page:int = 1, page_size:int =20, db: AsyncSession = Depends(get_db), org_payload=Depends(organization_only)):
    return await get_admin_list_by_org(db, org_payload, page, page_size)


@org_admin_router.get("/detail/{admin_id}",dependencies=[Depends(organization_only)])
async def get_admin_detail(admin_id: int,db: AsyncSession = Depends(get_db),org_payload = Depends(organization_only)):
    return await get_admin_detail_by_org(db, admin_id, org_payload)


#  DELETE ADMIN
@org_admin_router .delete("/delete", dependencies=[Depends(organization_only)])
async def delete_admin(payload:DeleteAdmin, background_tasks: BackgroundTasks,db: AsyncSession = Depends(get_db), org_payload=Depends(organization_only)):
    await delete_admin_by_org(db, payload.admin_ids, org_payload,background_tasks=background_tasks)
    return {"status": True,"message": "Admin, you have been removed from the organization by the organization owner, and a notification email has been sent to your registered email address."}


customer_router = APIRouter(prefix="/org/customer", tags=["Organization Customer"])

#  CREATE CUSTOMER
@customer_router .post("/create", dependencies=[Depends(organization_only)])
async def create_customer(
    payload: CustomerCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    org_payload=Depends(organization_only)
):
    return await create_customers_from_json_file(db, payload, org_payload, background_tasks=background_tasks)

#  CUSTOMER LIST


@customer_router .get("/list", dependencies=[Depends(organization_only)])
async def customer_list( page: int = 1,
    page_size: int = 20,db: AsyncSession = Depends(get_db), org_payload=Depends(organization_only)):
    return await get_customer_list_by_org(db, org_payload,page, page_size)

# CUSTOMER DETAIL
@customer_router.put("/edit")
async def update_customer(
    payload: List[CustomerUpdateSchema],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(organization_only)
):
    return await update_customer_by_org(
        db=db,
        payload=payload,
        admin_payload=admin_payload,
        background_tasks=background_tasks
    )
#  DELETE CUSTOMER
@customer_router .delete("/delete", dependencies=[Depends(organization_only)])
async def delete_customer(
    payload:DeleteCustomer,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    org_payload=Depends(organization_only)
):
    await delete_customer_by_org(db, payload.customer_ids, org_payload, background_tasks=background_tasks)
    return {"status": "deleted"}

@customer_router.get("/detail/{customer_id}",dependencies=[Depends(organization_only)])
async def organization_customer_detail(customer_id: int,db: AsyncSession = Depends(get_db),org_payload = Depends(organization_only),):
    return await get_customer_detail(db, customer_id, org_payload)

#Admin Edit 

@org_admin_router.put("/update", dependencies=[Depends(organization_only)])
async def bulk_update_admins(
    payload: AdminBulkUpdate,
    db: AsyncSession = Depends(get_db),
    org_payload=Depends(organization_only)
):
    return await bulk_update_admins_by_org(
        db=db,
        payload=payload,
        org_payload=org_payload
    )


