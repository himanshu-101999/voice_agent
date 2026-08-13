from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends
from app.schemas.chatbot_customer_schema import AdminCreateCustomerPayload, DeleteForm, DeleteLeadForm
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.schemas.admin_schema import AdminLogin
from app.schemas.organization_schema import CustomerUpdateSchema, DeleteCustomer
from app.services.admin_services import admin_login_service, assign_lead_to_admin,create_customer_by_org, create_customer_by_admin, delete_customer_by, delete_customer_lead, get_admins_by_org, get_customer_list_by_admin, get_customer_list_by_admin_without_pagination, get_single_lead_detail, resolve_lead_by_admin, update_customer_admin

from app.core.role_guards import admin_only,organization_only
from app.services.admin_services import delete_customer_form

from app.services.admin_services import (
    get_customer_form_list,
    get_single_form_detail,
    get_customer_detail_for_admin,
    assign_form_to_admin,
    resolve_form_by_admin,
    get_lead_form_list
)



admin_router = APIRouter(prefix="/admin", tags=["Admin Auth"])

@admin_router.post("/login")
async def admin_login(payload: AdminLogin, db: AsyncSession = Depends(get_db)):
    return await admin_login_service(db, payload.email, payload.password)

@admin_router.post("/logout")
async def admin_logout():
    return {"message": "Admin logout successful"}

admin_customer_router = APIRouter(prefix="/admin/dashboard", tags=["Admin Dashboard"])

@admin_customer_router.get("/admins_list")
async def get_admins(
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    org_id = admin_payload["company_id"]
    admin_id = admin_payload["user_id"]
    admins = await get_admins_by_org(db, org_id,admin_id)

    return {
        "organization_id": org_id,
        "total_admins": len(admins),
        "data": admins
    }

@admin_customer_router.post("/customer_by_admin/create")
async def create_customer(
    payload: AdminCreateCustomerPayload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    return await create_customer_by_admin(db, payload, admin_payload, background_tasks=background_tasks)

@admin_customer_router.get("/customer/list", dependencies=[Depends(admin_only)])
async def customer_list_for_admin(page :int = 1, page_size:int = 20,db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_customer_list_by_admin(db, admin_payload,page, page_size,)

@admin_customer_router.get("/customer/list/assign")
async def customer_list_for_admin(db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_customer_list_by_admin_without_pagination(db, admin_payload)

@admin_customer_router.put("/customer/edit")
async def update_customer_by_admin(
    payload: List[CustomerUpdateSchema],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    return await update_customer_admin(
        db=db,
        payload=payload,
        admin_payload=admin_payload,
        background_tasks=background_tasks
    )

@admin_customer_router .delete("/delete", dependencies=[Depends(admin_only)])
async def delete_customer_by_admin(
    payload:DeleteCustomer,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    await delete_customer_by(db, payload.customer_ids, admin_payload, background_tasks=background_tasks)
    return {"status": "deleted"}


#  1. CUSTOMER FORM LIST
@admin_customer_router.get("/all-customer-forms", dependencies=[Depends(admin_only)])
async def customer_form_list(page :int = 1 , page_size:int = 20 ,db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_customer_form_list( db, admin_payload,page,page_size)

@admin_customer_router.post("/customer-form/{form_id}/assign", dependencies=[Depends(admin_only)])
async def assign_form(
    form_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await assign_form_to_admin(db, form_id, admin_payload)

@admin_customer_router.post("/customer-form/{form_id}/resolve", dependencies=[Depends(admin_only)])
async def resolve_form(
    form_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await resolve_form_by_admin(db, form_id, admin_payload)


#  2. SINGLE FORM DETAIL
@admin_customer_router.get("/customer-form/{form_id}", dependencies=[Depends(admin_only)])
async def customer_form_detail(form_id: int, db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_single_form_detail(db, form_id, admin_payload)

#  3. CUSTOMER DETAIL API
@admin_customer_router.get("/customer/{customer_id}", dependencies=[Depends(admin_only)])
async def customer_detail(customer_id: int, db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_customer_detail_for_admin(db, customer_id)


@admin_customer_router.post("/customer/create")
async def create_customer(
    payload: AdminCreateCustomerPayload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(organization_only),
):
    return await create_customer_by_org(db, payload, admin_payload, background_tasks=background_tasks)




@admin_customer_router.delete("/customer-form/delete", dependencies=[Depends(admin_only)])
async def delete_form(
    payload:DeleteForm,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    from app.services.admin_services import delete_customer_form
    return await delete_customer_form(db, payload.form_ids, admin_payload)


@admin_customer_router.get("/all-lead-forms", dependencies=[Depends(admin_only)])
async def lead_form_list(page:int= 1, page_size:int = 20, db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_lead_form_list(db, admin_payload, page , page_size)



@admin_customer_router.post("/lead-form/{lead_id}/assign", dependencies=[Depends(admin_only)])
async def assign_lead_form(
    lead_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await assign_lead_to_admin(db, lead_id, admin_payload)


@admin_customer_router.post("/lead-form/{lead_id}/resolve", dependencies=[Depends(admin_only)])
async def resolve_form(
    lead_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await resolve_lead_by_admin(db, lead_id, admin_payload)


@admin_customer_router.get("/customer-lead/{lead_id}", dependencies=[Depends(admin_only)])
async def customer_lead_form_detail(lead_id: int, db: AsyncSession = Depends(get_db), admin_payload=Depends(admin_only)):
    return await get_single_lead_detail(db, lead_id, admin_payload)



@admin_customer_router.delete("/customer-lead/delete", dependencies=[Depends(admin_only)])
async def delete_form(
    payload:DeleteLeadForm,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)):

    return await delete_customer_lead(db, payload.lead_ids, admin_payload)
