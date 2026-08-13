import json
from typing import List, Optional
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.chatbot_services import generate_embedding
from app.services.pincorn_issus import create_index_for_issue, upload_vectors_to_pinecone
import pandas as pd
from app.models.customer_model import Customer
from app.services.chatbot_services import upload_records_service,upload_records_customer
from app.services.organization_services import json_bytes_to_records
from app.models.customer_services_model import CustomerService, ServiceNameLookup
from app.models.org_model import Organization
from app.schemas.customer_service_schema import AdminAddCustomerServiceSchema,  BulkCustomerServiceDelete, CustomerServiceUpdate
from sqlalchemy import select, func
from pinecone import Pinecone

from app.core.config import settings
pc = Pinecone(api_key=settings.PINECONE_API_KEY)

CUSTOMER_INDEX = "customers"


def _upload_customer_service_records_sync(
    customer_id: str,
    records: list[dict],
    org_id: str,
    customer_service_id: str
):
    upload_records_service(
        user_id=customer_id,
        records=records,
        org_id=org_id,
        customer_service_id=customer_service_id
    )


def _delete_customer_services_from_pinecone_sync(
    jobs: list[dict]
):
    for job in jobs:
        delete_single_customer_service_from_pinecone(
            customer_id=job["customer_id"],
            customer_service_id=job["customer_service_id"],
            org_id=job["org_id"]
        )

async def add_customer_service_by_admin(
    db: AsyncSession,
    customer_id: int,
    payload: AdminAddCustomerServiceSchema,
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):
    org_id = admin_payload["company_id"]

    #  Validate Customer
    customer = await db.get(Customer, customer_id)
    if not customer or customer.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Customer not found")

    service_lookup = await db.get(ServiceNameLookup, payload.service_name_id)
    if not service_lookup or service_lookup.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Service not found")

    customer_service = CustomerService(
        customer_id=customer.id,
        organization_id=org_id,
        customer_service_id=service_lookup.id,

        service_start_date=payload.service_start_date,
        service_end_date=payload.service_end_date,

        service_status=payload.service_status,
        price=payload.price,
        billing_cycle=payload.billing_cycle,
        renewal_date=payload.renewal_date,
    )

    db.add(customer_service)
    await db.flush()   # get ID

    pinecone_payload = {
    "type": "customer_service",
    "service": {
        "id": service_lookup.id,
        "name": service_lookup.service_name,
        "status": payload.service_status,
        "price": payload.price,
        "billing_cycle": payload.billing_cycle,
        "service_start_date": payload.service_start_date.isoformat(),
        "service_end_date": payload.service_end_date.isoformat() if payload.service_end_date else None,
        "renewal_date": payload.renewal_date.isoformat() if payload.renewal_date else None,
    }
}
    records = json_bytes_to_records(
        json.dumps(pinecone_payload).encode("utf-8"),
        str(customer.id)
    )


    for i, record in enumerate(records):
        record["id"] = f"customer:{customer.id}:service:{customer_service.id}:{i}"
        record["customer_id"] = str(customer.id)
        record["org_id"] = str(org_id)
        record["service_name"] = service_lookup.service_name
        record["service_id"] = str(customer_service.id)
        record["type"] = "customer_service"

    if background_tasks is not None:
        background_tasks.add_task(
            _upload_customer_service_records_sync,
            str(customer.id),
            records,
            str(org_id),
            str(customer_service.id),
        )
    else:
        _upload_customer_service_records_sync(
            str(customer.id),
            records,
            str(org_id),
            str(customer_service.id),
        )

    await db.commit()

    return {
        "message": "Customer service added successfully",
        "customer_id": customer.id,
        "service_name": service_lookup.service_name,
        "service_id": customer_service.id
    }


async def update_customer_services(
    db: AsyncSession,
    payload: List[CustomerServiceUpdate],
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):
    org_id = admin_payload["company_id"]

    updated = []
    errors = []

    pinecone_jobs = []

    for customer_data in payload:

        customer = await db.get(Customer, customer_data.customer_id)
        if not customer or customer.organization_id != org_id:
            errors.append({
                "customer_id": customer_data.customer_id,
                "error": "Customer not found"
            })
            continue

        for service_data in customer_data.services:
            try:
                customer_service = await db.get(
                    CustomerService,
                    service_data.service_id
                )

                if (
                    not customer_service
                    or customer_service.organization_id != org_id
                ):
                    errors.append({
                        "service_id": service_data.service_id,
                        "error": "Service not found"
                    })
                    continue

                for field, value in service_data.dict(
                    exclude_unset=True
                ).items():
                    setattr(customer_service, field, value)

                await db.flush()

                service_lookup = await db.get(
                    ServiceNameLookup,
                    customer_service.customer_service_id
                )

                pinecone_payload = {
                    "type": "customer_service",
                    "service": {
                        "id": service_lookup.id,
                        "name": service_lookup.service_name,
                        "status": customer_service.service_status,
                        "price": customer_service.price,
                        "billing_cycle": customer_service.billing_cycle,
                    }
                }

                records = json_bytes_to_records(
                    json.dumps(pinecone_payload).encode("utf-8"),
                    str(customer.id)
                )

                # Same vector IDs
                for i, record in enumerate(records):
                    record["id"] = (
                        f"customer:{customer.id}:service:{customer_service.id}:{i}"
                    )
                    record["customer_id"] = str(customer.id)
                    record["org_id"] = str(org_id)
                    record["service_name"] = service_lookup.service_name
                    record["service_id"] = str(customer_service.id)
                    record["type"] = "customer_service"

                pinecone_jobs.append({
                    "customer_id": str(customer.id),
                    "records": records,
                    "org_id": str(org_id),
                    "customer_service_id": str(customer_service.id),
                })

                updated.append({
                    "customer_id": customer.id,
                    "service_id": customer_service.id
                })

            except Exception as e:
                errors.append({
                    "customer_id": customer.id,
                    "service_id": service_data.service_id,
                    "error": str(e)
                })

    await db.commit()

    if pinecone_jobs:
        if background_tasks is not None:
            for job in pinecone_jobs:
                background_tasks.add_task(
                    _upload_customer_service_records_sync,
                    job["customer_id"],
                    job["records"],
                    job["org_id"],
                    job["customer_service_id"],
                )
        else:
            for job in pinecone_jobs:
                _upload_customer_service_records_sync(
                    job["customer_id"],
                    job["records"],
                    job["org_id"],
                    job["customer_service_id"],
                )

    return {
        "message": "Bulk update completed",
        "updated": updated,
        "errors": errors
    }

async def get_all_customers_with_services(
    db: AsyncSession,
    admin_payload,
    page: int = 1,
    page_size: int = 20
):
    org_id = admin_payload["company_id"]

    total_query = await db.execute(
        select(func.count(Customer.id))
        .where(Customer.organization_id == org_id)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    stmt = (
        select(
            Customer.id.label("customer_id"),
            Customer.name.label("customer_name"),
            func.count(CustomerService.id).label("total_services"),
            func.min(CustomerService.created_at).label("created_at")
        )
        .outerjoin(
            CustomerService,
            CustomerService.customer_id == Customer.id
        )
        .where(Customer.organization_id == org_id)
        .group_by(Customer.id)
        .order_by(Customer.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    rows = result.all()

    return {
        "page": page,
        "page_size": page_size,
        "total_customers": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": [
            {
                "customer_id": row.customer_id,
                "customer_name": row.customer_name,
                "total_services": row.total_services,
                "created_at": row.created_at
            }
            for row in rows
        ]
    }


async def get_all_services_by_org(
    db: AsyncSession,
    admin_payload,
    page: int = 1,
    page_size: int = 20
):
    org_id = admin_payload["company_id"]


    total_query = await db.execute(
        select(func.count(CustomerService.id))
        .where(CustomerService.organization_id == org_id)
    )
    total_records = total_query.scalar()


    offset = (page - 1) * page_size

    stmt = (
        select(
            CustomerService.id.label("customer_service_id"),
            Customer.id.label("customer_id"),
            Customer.name.label("customer_name"),
            ServiceNameLookup.service_name,
            CustomerService.service_status,
            CustomerService.price,
            CustomerService.billing_cycle,
            CustomerService.service_start_date,
            CustomerService.service_end_date,
            CustomerService.renewal_date,
        )
        .join(Customer, Customer.id == CustomerService.customer_id)
        .join(
            ServiceNameLookup,
            ServiceNameLookup.id == CustomerService.customer_service_id
        )
        .where(CustomerService.organization_id == org_id)
        .order_by(CustomerService.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    rows = result.all()

    return {
        "organization_id": org_id,
        "page": page,
        "page_size": page_size,
        "total_services": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "services": [
            {
                "customer_service_id": r.customer_service_id,
                "customer": {
                    "id": r.customer_id,
                    "name": r.customer_name
                },
                "service_name": r.service_name,
                "status": r.service_status,
                "price": r.price,
                "billing_cycle": r.billing_cycle,
                "renewal_date": r.renewal_date
            }
            for r in rows
        ]
    }

async def get_single_service_detail(
    db: AsyncSession,
    customer_service_id: int,
    admin_payload):

    org_id = admin_payload["company_id"]

    stmt = (
        select(
            CustomerService.id.label("customer_service_id"),
            Customer.id.label("customer_id"),
            Customer.name.label("customer_name"),
            ServiceNameLookup.id.label("service_id"),
            ServiceNameLookup.service_name,
            ServiceNameLookup.description,
            CustomerService.service_status,
            CustomerService.price,
            CustomerService.billing_cycle,
            CustomerService.service_start_date,
            CustomerService.service_end_date,
            CustomerService.renewal_date,
            CustomerService.created_at,
            CustomerService.updated_at,
        )
        .join(Customer, Customer.id == CustomerService.customer_id)
        .join(ServiceNameLookup, ServiceNameLookup.id == CustomerService.customer_service_id)
        .where(
            CustomerService.id == customer_service_id,
            CustomerService.organization_id == org_id
        )
    )

    result = await db.execute(stmt)
    row = result.first()

    if not row:
        raise HTTPException(status_code=404, detail="Service not found")

    return {
        "customer_service_id": row.customer_service_id,
        "customer": {
            
            "name": row.customer_name
        },
        "service": {
            "name": row.service_name,
        },
        "status": row.service_status,
        "price": row.price,
        "billing_cycle": row.billing_cycle,
        "service_start_date": row.service_start_date,
        "service_end_date": row.service_end_date,
        "renewal_date": row.renewal_date,
        "created_at": row.created_at,
        "updated_at": row.updated_at
    }



async def get_services_by_customer_for_admin(
    db: AsyncSession,
    customer_id: int,
    admin_payload
):
    org_id = admin_payload["company_id"]

    stmt = (
        select(
            Customer.id.label("customer_id"),
            Customer.name.label("customer_name"),

            ServiceNameLookup.service_name,

            CustomerService.service_start_date,
            CustomerService.service_end_date,
            CustomerService.service_status,
            CustomerService.price,
            CustomerService.billing_cycle,
            CustomerService.renewal_date,
            CustomerService.created_at
        )
        .join(CustomerService, CustomerService.customer_id == Customer.id)
        .join(ServiceNameLookup, ServiceNameLookup.id == CustomerService.customer_service_id)
        .where(
            Customer.id == customer_id,
            Customer.organization_id == org_id
        )
        .order_by(CustomerService.created_at.desc())
    )

    result = await db.execute(stmt)
    rows = result.all()

    if not rows:
        raise HTTPException(status_code=404, detail="No services found for this customer")

    response = {
        "customer_id": rows[0].customer_id,
        "customer_name": rows[0].customer_name,
        "services": []
    }

    for row in rows:
        response["services"].append({
            "service_name": row.service_name,
            "service_start_date": row.service_start_date,
            "service_end_date": row.service_end_date,
            "service_status": row.service_status,
            "price": row.price,
            "billing_cycle": row.billing_cycle,
            "renewal_date": row.renewal_date,
            "created_at": row.created_at
        })

    return response


async def delete_single_customer_service_by_admin(
    db: AsyncSession,
    payload: BulkCustomerServiceDelete,
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):
    org_id = admin_payload["company_id"]

    if not org_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    deleted_map = {}
    pinecone_delete_jobs = []

    try:
        for item in payload.customers:

            customer = await db.get(Customer, item.customer_id)

            if not customer or customer.organization_id != org_id:
                continue  
            result = await db.execute(
                select(CustomerService).where(
                    CustomerService.id.in_(item.service_ids),
                    CustomerService.customer_id == item.customer_id,
                    CustomerService.organization_id == org_id
                )
            )

            services = result.scalars().all()

            if not services:
                continue

            deleted_service_ids = []

            for service in services:

                pinecone_delete_jobs.append({
                    "customer_id": str(item.customer_id),
                    "customer_service_id": str(service.id),
                    "org_id": str(org_id),
                })

                await db.delete(service)
                deleted_service_ids.append(service.id)

            if deleted_service_ids:
                deleted_map[item.customer_id] = deleted_service_ids

        await db.commit()

        if pinecone_delete_jobs:
            if background_tasks is not None:
                background_tasks.add_task(
                    _delete_customer_services_from_pinecone_sync,
                    pinecone_delete_jobs
                )
            else:
                _delete_customer_services_from_pinecone_sync(
                    pinecone_delete_jobs
                )

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete services. Please try again."
        )

    return {
        "success": True,
        "deleted_data": deleted_map,
        "message": "Selected customer services deleted successfully"
    }


def delete_single_customer_service_from_pinecone(
    customer_id: str,
    customer_service_id: str,
    org_id: str
):
    index = pc.Index(CUSTOMER_INDEX)

    index.delete(
        namespace=customer_id,
        filter={
            "type": "customer_service",
            "customer_service_id": customer_service_id,
            "org_id": org_id
        }
    )



async def get_services_by_org(
    db: AsyncSession,
    organization_id: int,
):


    stmt = select(ServiceNameLookup).where(
        ServiceNameLookup.organization_id == organization_id
    )

    result = await db.execute(stmt)
    services = result.scalars().all()

    return [
        {
            "id": service.id,
            "service_name": service.service_name,
        }
        for service in services
    ]





async def get_customers_by_org(
    db: AsyncSession,
    organization_id: int,
    active_only: bool = True,
    page :int = 1,
    page_size:int = 20
):
    """
    Return paginated customer id + name for a given organization
    """


    base_query = select(Customer).where(
        Customer.organization_id == organization_id
    )

    if active_only:
        base_query = base_query.where(
            Customer.account_status == "active"
        )

    total_query = await db.execute(
        select(func.count(Customer.id))
        .where(Customer.organization_id == organization_id)
        .where(
            Customer.account_status == "active"
            if active_only else True
        )
    )
    total_records = total_query.scalar()


    offset = (page - 1) * page_size

    stmt = (
        base_query
        .order_by(Customer.id.desc())
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    rows = result.scalars().all()

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": [
            {
                "id": row.id,
                "name": row.name
            }
            for row in rows
        ]
    }

async def create_service_for_org(
    db: AsyncSession,
    payload,
    admin_payload
):
    org_id = admin_payload["company_id"] 

    # Check organization exists
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    result = await db.execute(
        select(ServiceNameLookup).where(
            ServiceNameLookup.organization_id == org_id,
            ServiceNameLookup.service_name.ilike(payload.service_name)
        )
    )
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=400,
            detail="Service already exists for this organization"
        )

    service = ServiceNameLookup(
        organization_id=org_id,
        service_name=payload.service_name,
        description=payload.description,
        is_active=payload.is_active
    )

    db.add(service)
    await db.commit()
    await db.refresh(service)

    return {
        "message": "Service created successfully",
        "service": {
            "id": service.id,
            "service_name": service.service_name,
            "description": service.description,
            "is_active": service.is_active
        }
    }
