import re
import secrets
from typing import List, Optional
import uuid
from fastapi import BackgroundTasks, HTTPException,status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, update
from app.schemas.organization_schema import CustomerUpdateSchema ,AdminBulkUpdate
from app.services.chatbot_services import delete_customer_vectors_sync, upload_records_customer
from app.utils.email_sender import send_admin_verification_email, send_org_admin_creation_email, send_org_admin_deleted_email
from sqlalchemy.future import select
from sqlalchemy.exc import SQLAlchemyError
from app.models.admin_model import Admin
from app.models.org_model import Organization
from app.core.security import create_email_token, decode_email_token, hash_password, validate_password
from app.models.customer_model import Customer, CustomerForm, Lead
from app.models.customer_services_model import CustomerService, ServiceNameLookup
from app.models.org_model import Organization
from app.core.security import verify_password, create_access_token
import json
from sqlalchemy.ext.asyncio import AsyncSession
from pinecone.exceptions import PineconeApiException


def _upload_customer_records_bulk_sync(jobs: list[dict]):
    for job in jobs:
        upload_records_customer(
            user_id=str(job["user_id"]),
            records=job["records"],
            org_id=job["org_id"],
        )


def _delete_customer_vectors_bulk_sync(customer_ids: list[int]):
    for customer_id in customer_ids:
        delete_customer_vectors_sync(str(customer_id))



async def organization_login_service(db, email: str, password: str, role: int):

    # ================= ADMIN LOGIN =================
    if role == 3:
        result = await db.execute(
            select(Admin).where(Admin.email == email)
        )
        admin = result.scalar_one_or_none()

        if not admin:
            raise HTTPException(status_code=404, detail="Admin not found")

        if not admin.is_active:
            raise HTTPException(status_code=403, detail="Admin account disabled")

        if not admin.hashed_password:
            raise HTTPException(status_code=400, detail="Password not set")

        if not verify_password(password, admin.hashed_password):
            raise HTTPException(status_code=400, detail="Invalid credentials")

        token = create_access_token(
            user_id=admin.id,
            email=admin.email,
            company_id=admin.organization_id,
            role=admin.role
        )

        return {
            "access_token": token,
            "token_type": "bearer",
            "role": admin.role,
            "type": "admin",
            "admin_name": admin.name,
            "org_id": admin.organization_id,
            "org_name": admin.org_name,
            "role_type":admin.role_type
        }

    # ================= ORGANIZATION LOGIN =================
    elif role == 2:
        result = await db.execute(
            select(Organization).where(Organization.email == email)
        )
        org = result.scalar_one_or_none()

        if not org:
            raise HTTPException(status_code=404, detail="Organization not found")

        if not org.is_active:
            raise HTTPException(status_code=403, detail="Organization disabled")

        if not org.hashed_password:
            raise HTTPException(status_code=400, detail="Password not set")

        if not verify_password(password, org.hashed_password):
            raise HTTPException(status_code=400, detail="Invalid credentials")

        token = create_access_token(
            user_id=org.id,
            email=org.email,
            company_id=org.id,
            role=org.role
        )

        return {
            "access_token": token,
            "token_type": "bearer",
            "role": org.role,
            "organization": org.id,
            "organization_name": org.oname
        }

    # ================= INVALID ROLE =================
    else:
        raise HTTPException(status_code=400, detail="Invalid role")

async def create_admin_by_org(db, payload, org_payload,background_tasks: BackgroundTasks):

    org_id = org_payload["company_id"]

    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(status_code=403, detail="Invalid organization")

    # Email duplicate check
    result = await db.execute(
        select(Admin).where(Admin.email == payload.email)
    )
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Admin with this email already exists")


    org = await db.get(Organization, org_id)

    admin = Admin(
        name=payload.name,
        email=payload.email,
        phone_no=payload.phone_no,
        description=payload.description,
        hashed_password=None,
        organization_id=org.id,
        org_name=org.oname,
        role_type= payload.role_type,
        role=3,
        is_active=True,
        is_verified=False
    )

    db.add(admin)
    await db.commit()
    await db.refresh(admin)

    token = create_email_token(payload.email)

    send_admin_verification_email(
        email=admin.email,
        token=token,
        background_tasks=background_tasks
    )
    return {
        "success": True,
        "message": "Admin created successfully. Login credentials have been sent to the admin's email address."
    }

async def verify_email_service_admin(db, token: str):

    email = decode_email_token(token)

    if not email:
        raise HTTPException(status_code=400, detail="Invalid token")

    result = await db.execute(
        select(Admin).where(Admin.email == email)
    )
    admin = result.scalar_one_or_none()

    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    if admin.is_verified:
        return {
            "message": "Email already verified",
            "email": email
        }

    admin.is_verified = True
    await db.commit()

    return RedirectResponse(
            url=f"https://xperiential.io/create-new-password?token={token}"
            # url=f"https://xperiential.io/create-new-password?token={token}"
        )


async def get_admin_list_by_org(db, org_payload,page: int = 1,page_size: int = 20):

    org_id = org_payload["company_id"]

    total_query = await db.execute(
        select(func.count(Admin.id)).where(Admin.organization_id == org_id)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    result = await db.execute(
        select(Admin)
        .where(Admin.organization_id == org_id)
        .order_by(Admin.id.desc())
        .offset(offset)
        .limit(page_size)
    )

    admins = result.scalars().all()

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": [
            {
                "id": a.id,
                "name": a.name,
                "email": a.email,
                "phone": a.phone_no,
                "description": a.description,
                "queries_solved_count": a.queries_solved_count,
                "is_active": a.is_active,
                "created_at": a.created_at
            }
            for a in admins
        ]
    }

async def delete_admin_by_org(
    db: AsyncSession,
    admin_ids: list[int],
    org_payload,
    background_tasks: BackgroundTasks
):
    org_id = org_payload.get("company_id")

    if not org_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    if not admin_ids:
        raise HTTPException(status_code=400, detail="No admin IDs provided")

    result = await db.execute(
        select(Admin).where(
            Admin.id.in_(admin_ids),
            Admin.organization_id == org_id
        )
    )
    admins = result.scalars().all()

    if not admins:
        raise HTTPException(status_code=404, detail="No valid admins found")

    deleted_count = 0

    try:
        for admin in admins:

            await db.execute(
                update(CustomerForm)
                .where(CustomerForm.form_assigned_admin_id == admin.id)
                .values(
                    form_assigned_admin_id=None,
                    form_assigned_admin=None
                )
            )

            await db.execute(
                update(Lead)
                .where(Lead.form_assigned_admin_id == admin.id)
                .values(
                    form_assigned_admin_id=None,
                    form_assigned_admin=None
                )
            )

            await db.delete(admin)

            send_org_admin_deleted_email(
                admin_email=admin.email,
                admin_name=admin.name,
                background_tasks=background_tasks
            )

            deleted_count += 1

        await db.commit()

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete admins. Please try again."
        )

    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"{deleted_count} admins removed successfully and notification emails sent."
    }

async def get_admin_detail_by_org(
    db: AsyncSession,
    admin_id: int,
    org_payload
):
    org_id = org_payload["company_id"]

    result = await db.execute(
        select(Admin).where(
            Admin.id == admin_id,
            Admin.organization_id == org_id
        )
    )

    admin = result.scalar_one_or_none()

    if not admin:
        raise HTTPException(
            status_code=404,
            detail="Admin not found"
        )

    return {
        "id": admin.id,
        "name": admin.name,
        "email": admin.email,
        "phone": admin.phone_no,
        "description": admin.description,
        "queries_solved_count": admin.queries_solved_count,
        "is_active": admin.is_active,
        "created_at": admin.created_at
    }

async def create_customers_from_json_file(
    db,
    raw_json,
    org_payload,
    background_tasks: Optional[BackgroundTasks] = None
):

    org_id = org_payload["company_id"]
    org = await db.get(Organization, org_id)

    try:
        data = json.loads(raw_json)
    except:
        raise HTTPException(status_code=400, detail="Invalid JSON file")

    created_customers = []
    pinecone_jobs = []

    if isinstance(data, dict):
        customers_data = [data]

    elif isinstance(data, list):
        customers_data = data

    else:
        raise HTTPException(status_code=400, detail="Invalid JSON structure")
    count = 0
    for item in customers_data:
        count+=1

    # -------- NAME MAPPING --------
        first_name = (
            item.get("First Name")
            or item.get("first_name")
            or item.get("firstname")
            or (
                item.get("customer", {}).get("name", {}).get("first")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        last_name = (
            item.get("Last Name")
            or item.get("last_name")
            or item.get("lastname")
            or (
                item.get("customer", {}).get("name", {}).get("last")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        name = f"{first_name or 'Unknown'} {last_name or ''}".strip()

        # -------- EMAIL MAPPING --------
        email = (
            item.get("Email")
            or item.get("email")
            or (
                item.get("customer", {}).get("email")
                if isinstance(item.get("customer"), dict) else None
            )
            or "unknown@example.com"
        )
        # -------- PHONE --------
        phone = (
            item.get("Phone")
            or item.get("phone")
            or (
                item.get("customer", {}).get("phone")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        # -------- LOCATION --------
        location = (
            item.get("Location")
            or item.get("city")
            or (
                item.get("customer", {}).get("address", {}).get("city")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        # -------- ADDRESS --------
        address = (
            item.get("Address")
            or item.get("address")
            or (
                item.get("customer", {}).get("address", {}).get("street")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        # -------- COUNTRY --------
        country = (
            item.get("Country")
            or item.get("country")
            or (
                item.get("customer", {}).get("address", {}).get("country")
                if isinstance(item.get("customer"), dict) else None
            )
        )

        customer = Customer(
            name=name,
            email=email,
            phone=str(phone) if phone else None,
            address=str(address) if address else None,
            city=str(location) if location else None,
            country=str(country) if country else None,

            services=item.get("services"),
            transactions=item.get("transactions"),
            restrictions=item.get("restrictions"),
            service_interruptions=item.get("serviceInterruptions"),

            organization_id=org.id,
            org_name=org.oname,
            role=4,

            account_status=(
                item.get("accountStatus")
                or item.get("account_status")
                or item.get("account_st")
                or "active"
            )
        )

        db.add(customer)

        await db.flush() 

        created_customers.append({
            "id": customer.id,
            "name": customer.name,
            "email": customer.email,
            "location":customer.country
        })


        pinecone_records = json_bytes_to_records(
            json.dumps(item).encode(),
            customer.id
        )

        for record in pinecone_records:
            record["customer_id"] = str(customer.id)   
            record["org_id"] = str(org.id)

        pinecone_jobs.append({
            "user_id": str(customer.id),
            "records": pinecone_records,
            "org_id": org.id,
        })

            


    await db.commit()

    if pinecone_jobs:
        if background_tasks is not None:
            background_tasks.add_task(
                _upload_customer_records_bulk_sync,
                pinecone_jobs
            )
        else:
            try:
                _upload_customer_records_bulk_sync(pinecone_jobs)
            except PineconeApiException as e:
                if "max namespaces" in str(e):
                    raise HTTPException(
                        status_code=400,
                        detail="Pinecone namespace limit reached (100). Please contact admin or clear old data."
                    )
                raise

    return {
        "total_created": len(created_customers),
        "customers": created_customers
    }

def chunk_text(text: str, size=500, overlap=100):
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap
    return chunks


def flatten_json(obj):
    if isinstance(obj, dict):
        return " | ".join([f"{k}: {flatten_json(v)}" for k, v in obj.items()])
    elif isinstance(obj, list):
        return " | ".join([flatten_json(i) for i in obj])
    return str(obj)



def json_bytes_to_records(raw_json: bytes, customer_id: str):
    data = json.loads(raw_json)
    flat_text = flatten_json(data)
    chunks = chunk_text(flat_text)

    return [
        {
            "_id": f"customer-{customer_id}-chunk-{i}",
            "chunk_text": c
        }
        for i, c in enumerate(chunks)
    ]
async def get_customer_list_by_org(db, org_payload,page: int = 1,limit: int = 20):

    org_id = org_payload["company_id"]

    total_query = await db.execute(
        select(func.count(Customer.id)).where(Customer.organization_id == org_id)
    )
    total_records = total_query.scalar()


    offset = (page - 1) * limit

    result = await db.execute(
        select(Customer)
        .where(Customer.organization_id == org_id)
        .order_by(Customer.id.desc())
        .offset(offset)
        .limit(limit)
    )

    customers = result.scalars().all()

    return {
        "page": page,
        "limit": limit,
        "total": total_records,
        "total_pages": (total_records + limit - 1) // limit,
        "data": [
            {
                "id": c.id,
                "name": c.name,
                "email": c.email,
                "account_status": c.account_status,
                "location": c.city,
                "created_at": c.created_at
            }
            for c in customers
        ]
    }



async def delete_customer_by_org(
    db: AsyncSession,
    customer_ids:list[int],
    org_payload,
    background_tasks: Optional[BackgroundTasks] = None
):
    org_id = org_payload["company_id"]

    if not org_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    if not customer_ids:
        raise HTTPException(status_code=400, detail="No customer IDs provided")
    
    result = await db.execute(
        select(Customer).where(
            Customer.id.in_(customer_ids),
            Customer.organization_id == org_id
        )
    )
    customers = result.scalars().all()

    if not customers:
        raise HTTPException(status_code=404, detail="No valid customers found")

    deleted_ids = []

    try:
        for customer in customers:
            await db.delete(customer)
            deleted_ids.append(customer.id)

        await db.commit()

        if deleted_ids:
            if background_tasks is not None:
                background_tasks.add_task(
                    _delete_customer_vectors_bulk_sync,
                    deleted_ids
                )
            else:
                _delete_customer_vectors_bulk_sync(deleted_ids)

    except Exception as e:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail=str(e)
    )

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_customer_ids": deleted_ids,
        "message": f"{len(deleted_ids)} customers deleted successfully"
    }


async def update_customer_by_org(
    db: AsyncSession,
    payload: List[CustomerUpdateSchema],
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):

    org_id = admin_payload["company_id"]

    updated_customers = []
    errors = []

    for customer_data in payload:

        customer = await db.get(Customer, customer_data.customer_id)

        if not customer or customer.organization_id != org_id:
            errors.append({
                "customer_id": customer_data.customer_id,
                "error": "Customer not found"
            })
            continue

        first_name, last_name = (
            customer.name.split(" ", 1)
            if " " in customer.name
            else (customer.name, "")
        )

        if customer_data.first_name:
            first_name = customer_data.first_name

        if customer_data.last_name:
            last_name = customer_data.last_name

        customer.name = f"{first_name} {last_name}".strip()

        if customer_data.email:
            customer.email = customer_data.email

        if customer_data.phone:
            customer.phone = customer_data.phone

        if customer_data.city:
            customer.city = customer_data.city

        updated_customers.append(customer.id)

    await db.commit()

    pinecone_jobs = []

    for customer_id in updated_customers:
        customer = await db.get(Customer, customer_id)

        customer_json = {
            "name": customer.name,
            "email": customer.email,
            "phone": customer.phone,
            "city": customer.city,
            "account_status": customer.account_status
        }

        pinecone_records = json_bytes_to_records(
            json.dumps(customer_json).encode(),
            customer.id
        )

        for record in pinecone_records:
            record["customer_id"] = str(customer.id)
            record["org_id"] = str(org_id)

        pinecone_jobs.append({
            "user_id": str(customer.id),
            "records": pinecone_records,
            "org_id": org_id,
        })

    if pinecone_jobs:
        if background_tasks is not None:
            background_tasks.add_task(_upload_customer_records_bulk_sync, pinecone_jobs)
        else:
            _upload_customer_records_bulk_sync(pinecone_jobs)

    return {
        "success": True,
        "updated_count": len(updated_customers),
        "updated_customer_ids": updated_customers,
        "errors": errors
    }

async def get_customer_detail(db, customer_id: int, payload):

    org_id = payload["company_id"]

    customer = await db.get(Customer, customer_id)

    if not customer or customer.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Customer not found")
    
    name_parts = (customer.name or "").split(" ", 1)

    first_name = name_parts[0] if len(name_parts) > 0 else ""
    last_name = name_parts[1] if len(name_parts) > 1 else ""

    service_stmt = (
        select(
            CustomerService.id.label("customer_service_id"),
            ServiceNameLookup.service_name,
            CustomerService.service_status,
            CustomerService.price,
            CustomerService.billing_cycle,
            CustomerService.renewal_date,
        )
        .join(
            ServiceNameLookup,
            ServiceNameLookup.id == CustomerService.customer_service_id
        )
        .where(
            CustomerService.customer_id == customer_id,
            CustomerService.organization_id == org_id
        )
        .order_by(CustomerService.created_at.desc())
    )
    service_result = await db.execute(service_stmt)
    services = [
        {
            "service_id": row.customer_service_id,
            "service_name": row.service_name,
            "status": row.service_status,
            "price": row.price,
            "billing_cycle": row.billing_cycle,
            "renewal_date": row.renewal_date,
        }
        for row in service_result
    ]

    form_stmt = (
        select(
            CustomerForm.id,
            CustomerForm.form_title,
            CustomerForm.form_status,
            CustomerForm.created_at,
        )
        .where(
            CustomerForm.customer_id == customer_id,
            CustomerForm.organization_id == org_id
        )
        .order_by(CustomerForm.created_at.desc())
    )
    form_result = await db.execute(form_stmt)
    forms = form_result.all()

    return {
        "id": customer.id,
        "first_name": first_name,
        "last_name": last_name,
        "email": customer.email,
        "phone": customer.phone,
        "address": customer.address,
        "city": customer.city,
        "country": customer.country,
        "status": customer.account_status,
        "created_at": customer.created_at,
        "services": services,
        "estimation_forms": {
            "total": len(forms),
            "forms": [
                {
                    "id": f.id,
                    "title": f.form_title,
                    "status": f.form_status,
                    "created_at": f.created_at
                }
                for f in forms
            ]
        }
    }

import os
from pinecone import Pinecone
from openai import OpenAI
from app.services.chatbot_services import generate_embedding

pc = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))
NON_INDEX = "nonverified" 

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

def create_index_non():
    if not pc.has_index(NON_INDEX):
        pc.create_index(
            name=NON_INDEX,
            dimension=3072,  
            metric="cosine",
            spec={
                "serverless": {
                    "cloud": "aws",
                    "region": "us-east-1"
                }
            }
        )

def clean_metadata(metadata: dict):
    """
    Remove None values because Pinecone does not allow null metadata
    """
    return {
        k: v for k, v in metadata.items()
        if v is not None
    }


def upsert_records(records, namespace: str, record_type: str):
    create_index_non()
    index = pc.Index(NON_INDEX)

    vectors = []

    for i, record in enumerate(records):

        if record_type == "building_unit":
            text = (
                f"Unit {record.get('UnitNumber')} has "
                f"{record.get('bedroom_count')} bedrooms, "
                f"is on floor {record.get('floor_number')}, "
                f"availability status is "
                f"{'available' if record.get('is_available') else 'not available'}. "
            )

            if record.get("rent_price") is not None:
                text += f"Monthly rent is {record.get('rent_price')} {record.get('currency')}. "

            if record.get("sale_price") is not None:
                text += f"Sale price is {record.get('sale_price')} {record.get('currency')}. "

            text += f"Unit size is {record.get('size_sq_m')} square meters."

        elif record_type == "unit_amenity":
            text = f"Unit amenity available: {record.get('Description')}."

        elif record_type == "building_amenity":
            text = f"Building amenity available: {record.get('Description')}."

        else:
            continue

        embedding = generate_embedding(text)

        record_id = (
            record.get("BuldingUnitID")
            or record.get("UnitAmenitiesID")
            or record.get("BuildingAmenitiesID")
            or f"{namespace}_{i}"
        )

        # -------- METADATA (NO NULLS) --------
        metadata = clean_metadata({
            "type": record_type,
            "text": text,
            "is_available": record.get("is_available"),
            "bedroom_count": record.get("bedroom_count"),
            "rent_price": record.get("rent_price"),
            "sale_price": record.get("sale_price"),
            "currency": record.get("currency")
        })

        vectors.append({
            "id": f"{record_type}_{record_id}",
            "values": embedding,
            "metadata": metadata
        })

    index.upsert(vectors=vectors, namespace=namespace)


async def bulk_update_admins_by_org(
    db: AsyncSession,
    payload: AdminBulkUpdate,
    org_payload
):
    org_id = org_payload["company_id"]

    updated_admins = []
    not_found_admins = []

    for item in payload.admins:

        result = await db.execute(
            select(Admin).where(
                Admin.id == item.admin_id,
                Admin.organization_id == org_id
            )
        )
        admin = result.scalar_one_or_none()

        if not admin:
            not_found_admins.append(item.admin_id)
            continue

        # Update only provided fields
        if item.name is not None:
            admin.name = item.name

        if item.phone_no is not None:
            admin.phone_no = item.phone_no

        if item.description is not None:
            admin.description = item.description

        updated_admins.append(admin.id)

    await db.commit()

    return {
        "success": True,
        "message": "Bulk admin update completed",
        "updated_admin_ids": updated_admins,
        "not_found_admin_ids": not_found_admins
    }
