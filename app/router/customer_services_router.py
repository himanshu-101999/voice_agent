from typing import List
from fastapi import APIRouter, BackgroundTasks, Depends
from app.schemas.customer_service_schema import AdminAddCustomerServiceSchema,  BulkCustomerServiceDelete, CustomerServiceUpdate, ServiceCreateSchema
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.services.customer_services_s import add_customer_service_by_admin, create_service_for_org, delete_single_customer_service_by_admin,get_all_customers_with_services, get_all_services_by_org, get_customers_by_org,get_services_by_customer_for_admin, get_services_by_org, get_single_service_detail, update_customer_services

from app.core.role_guards import admin_only



router = APIRouter(prefix="/admin", tags=["Admin Auth"])

@router.post("/customer/{customer_id}/services")

async def add_customer_service(
    customer_id: int,
    payload: AdminAddCustomerServiceSchema,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    return await add_customer_service_by_admin(
        db=db,
        customer_id=customer_id,
        payload=payload,
        admin_payload=admin_payload,
        background_tasks=background_tasks
    )

@router.put("/customers/services/edit")
async def bulk_update_customer_services(
    payload: List[CustomerServiceUpdate],
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await update_customer_services(
        db,
        payload,
        admin_payload,
        background_tasks=background_tasks
    )


@router.get("/customers/services")
async def list_customers_with_services(
    page:int= 1,
    page_size:int = 20,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    return await get_all_customers_with_services(db, admin_payload,page,page_size)

@router.get("/org/services")
async def get_org_services(
    page:int = 1,
    page_size:int = 20,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await get_all_services_by_org(db, admin_payload,page,page_size)

@router.get("/org/services/{customer_service_id}")
async def get_org_service_detail(
    customer_service_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await get_single_service_detail(db,customer_service_id,admin_payload)


@router.get("/customer/{customer_id}/services")
async def get_customer_services(
    customer_id: int,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    return await get_services_by_customer_for_admin(
        db=db,
        customer_id=customer_id,
        admin_payload=admin_payload
    )


@router.delete("/customer/services/")
async def delete_single_customer_service(
    payload: BulkCustomerServiceDelete,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await delete_single_customer_service_by_admin(
        db=db,
        payload=payload,
        admin_payload=admin_payload,
        background_tasks=background_tasks
    )

@router.post("/services_name_lookup")
async def create_service(
    payload: ServiceCreateSchema,
    db: AsyncSession = Depends(get_db),
    admin_payload=Depends(admin_only)
):
    return await create_service_for_org(db, payload, admin_payload)



@router.get("/services_name")
async def get_services_for_admin_org(
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    org_id = admin_payload["company_id"]

    services = await get_services_by_org(
        db=db,
        organization_id=org_id,
    )

    return {
        "organization_id": org_id,
        "services": services
    }

@router.get("/customers/list")
async def list_customers_for_admin_org(
    page:int = 1,
    page_size:int = 20,
    db: AsyncSession = Depends(get_db),
    admin_payload = Depends(admin_only)
):
    org_id = admin_payload["company_id"]

    customers = await get_customers_by_org(
        db=db,
        organization_id=org_id,
        active_only=True,
        page = page,
        page_size= page_size
    )

    return {
        "organization_id": org_id,
        "customers": customers
    }
