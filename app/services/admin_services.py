import json
from typing import List, Optional
from openai import OpenAI
from pinecone import Pinecone
from sqlalchemy import func
from sqlalchemy.future import select
from fastapi import BackgroundTasks, HTTPException, status
from app.models.admin_model import Admin
from app.core.security import verify_password, create_access_token
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.org_model import Organization
from app.models.customer_model import CustomerForm, Lead
from app.models.customer_model import Customer
from app.schemas.organization_schema import CustomerUpdateSchema
from app.services.chatbot_services import CUSTOMER_INDEX, create_index, delete_customer_vectors_sync, generate_embedding, upload_records_customer,upload_records_service
from app.services.organization_services import _upload_customer_records_bulk_sync, json_bytes_to_records
from app.models.customer_services_model import CustomerService, ServiceNameLookup

from app.core.config import settings
pc = Pinecone(api_key=settings.PINECONE_API_KEY)
client = OpenAI(api_key=settings.OPENAI_API_KEY)


def _upsert_customer_profile_sync(
    customer_id: int,
    org_id: int,
    first_name: str,
    last_name: str,
    email: str,
    phone: str,
    city: str,
    account_status: str = "active",
):
    profile_text = f"""
Customer Profile
First Name: {first_name}
Last Name: {last_name}
Email: {email}
Phone: {phone}
City: {city}
"""
    embedding = generate_embedding(profile_text)
    create_index()
    index = pc.Index(CUSTOMER_INDEX)
    index.upsert(
        vectors=[{
            "id": f"customer-{customer_id}-profile",
            "values": embedding,
            "metadata": {
                "type": "customer_detail",
                "customer_id": str(customer_id),
                "org_id": str(org_id),
                "first_name": first_name or "",
                "last_name": last_name or "",
                "email": email or "",
                "phone": phone or "",
                "account_status": account_status or "active",
                "role": "customer",
            }
        }],
        namespace=str(customer_id)
    )


def _bulk_upsert_customer_profiles_sync(profiles: list[dict], org_id: int):
    for p in profiles:
        _upsert_customer_profile_sync(
            customer_id=int(p["customer_id"]),
            org_id=org_id,
            first_name=p.get("first_name") or "",
            last_name=p.get("last_name") or "",
            email=p.get("email") or "",
            phone=p.get("phone") or "",
            city=p.get("city") or "",
            account_status=p.get("account_status") or "active",
        )


def _bulk_delete_customer_vectors_sync(customer_ids: list[int]):
    for customer_id in customer_ids:
        delete_customer_vectors_sync(str(customer_id))




async def admin_login_service(db, email: str, password: str):

    result = await db.execute(select(Admin).where(Admin.email == email))
    admin = result.scalar_one_or_none()

    if not admin or not verify_password(password, admin.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="Invalid admin email or password"
        )

    if not admin.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin account disabled"
        )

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
        "admin_name": admin.name,
        "org_id": admin.organization_id,
        "org_name": admin.org_name,
        "role_type":admin.role_type
    }


async def get_customer_list_by_admin(
    db,
    admin_payload,
    page: int= 1,
    page_size: int= 20
):
    org_id = admin_payload["company_id"]

    total_query = await db.execute(
        select(func.count(Customer.id))
        .where(Customer.organization_id == org_id)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    result = await db.execute(
        select(Customer)
        .where(Customer.organization_id == org_id)
        .order_by(Customer.id.desc())
        .offset(offset)
        .limit(page_size)
    )

    customers = result.scalars().all()

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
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
async def get_customer_list_by_admin_without_pagination(
    db,
    admin_payload
):
    org_id = admin_payload["company_id"]

    total_query = await db.execute(
        select(func.count(Customer.id))
        .where(Customer.organization_id == org_id)
    )
    total_records = total_query.scalar()

    result = await db.execute(
        select(Customer)
        .where(Customer.organization_id == org_id)
        .order_by(Customer.id.desc())
    )

    customers = result.scalars().all()

    return {
        "total": total_records,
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

async def get_admins_by_org(db: AsyncSession, org_id: int,admin_id :int):
    result = await db.execute(
        select(Admin)
        .where(Admin.organization_id == org_id,
               Admin.id != admin_id)
        .order_by(Admin.id.desc())
    )

    admins = result.scalars().all()

    return [
        {
            "id": admin.id,
            "name": admin.name,
            "email": admin.email,
            "phone_no": admin.phone_no,
            "organization_id": admin.organization_id,
            "org_name": admin.org_name,

        }
        for admin in admins
    ]
async def update_customer_admin(
    db,
    payload: List[CustomerUpdateSchema],
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):
    org_id = admin_payload["company_id"]

    updated_customers = []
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

        # --- Name handling ---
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

        # --- Other fields ---
        if customer_data.email:
            customer.email = customer_data.email

        if customer_data.phone:
            customer.phone = customer_data.phone

        if customer_data.city:
            customer.city = customer_data.city

        updated_customers.append(customer.id)

    await db.commit()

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

    # --- Upload to Pinecone ---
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
async def delete_customer_by(
    db,
    customer_ids:list[int],
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):

    org_id = admin_payload["company_id"]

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
                    _bulk_delete_customer_vectors_sync,
                    deleted_ids,
                )
            else:
                _bulk_delete_customer_vectors_sync(deleted_ids)

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete customers. Please try again."
        )

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_customer_ids": deleted_ids,
        "message": f"{len(deleted_ids)} customers deleted successfully"
    }


async def get_customer_form_list(
    db,
    admin_payload,
    page: int= 1,
    page_size: int= 20
):
    org_id = admin_payload["company_id"]


    total_query = await db.execute(
        select(func.count(CustomerForm.id))
        .where(CustomerForm.organization_id == org_id)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    stmt = (
        select(CustomerForm, Customer)
        .join(Customer, CustomerForm.customer_id == Customer.id)
        .where(CustomerForm.organization_id == org_id)
        .order_by(CustomerForm.id.desc())
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    rows = result.all()

    response = []
    for form, customer in rows:
        response.append({
            "id": form.id,
            "customer_id": form.customer_id,
            "customer_name": customer.name,
            "customer_email": customer.email,
            "form_title": form.form_title,
            "created_at": form.created_at,
            "from_assigned_admin": form.form_assigned_admin,
            "form_status": form.form_status
        })

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": response
    }


async def assign_form_to_admin(db, form_id: int, admin_payload):

    admin_id = admin_payload["user_id"]
    admin_email = admin_payload["sub"]

    form = await db.get(CustomerForm, form_id)

    if not form:
        raise HTTPException(status_code=404, detail="Form not found")

    if form.form_status == "working":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Form already assigned"
        )

    form.form_assigned_admin_id = admin_id
    form.form_assigned_admin = admin_email
    form.form_status = "working"

    db.add(form)
    await db.commit()

    return {
        "message": "Form successfully assigned",
        "form_id": form.id,
        "status": "working"
    }

async def resolve_form_by_admin(db, form_id: int, admin_payload):

    admin_id = admin_payload["user_id"]

    form = await db.get(CustomerForm, form_id)
    admin = await db.get(Admin, admin_id)

    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    if form.form_assigned_admin_id != admin_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned to this form"
        )

    if form.form_status != "resolved":
        form.form_status = "resolved"
        admin.queries_solved_count = (admin.queries_solved_count or 0) + 1

    db.add(form)
    db.add(admin)
    await db.commit()

    return {
        "message": "Form successfully resolved",
        "form_id": form.id,
        "status": "resolved"
    }



# SINGLE FORM DETAIL
async def get_single_form_detail(db, form_id: int, admin_payload):

    org_id = admin_payload["company_id"]

    stmt = (
        select(CustomerForm, Customer, Admin)
        .join(Customer, CustomerForm.customer_id == Customer.id)
        .outerjoin(Admin, CustomerForm.form_assigned_admin_id == Admin.id)
        .where(CustomerForm.id == form_id)
    )

    result = await db.execute(stmt)
    row = result.one_or_none()

    if not row:
        raise HTTPException(status_code=404, detail="Form not found")

    form, customer, assigned_admin = row

    if form.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Form not found")

    return {
        "id": form.id,
        "customer_id": form.customer_id,

        # Customer details
        "customer_name": customer.name,
        "customer_email": customer.email,

        # Form details
        "title": form.form_title,
        "form_data": form.form_description,
        "form_ai_agent_assistant_notes": form.form_ai_agent_assistant_notes,
        "form_status": form.form_status,

        "form_assigned_admin_id": form.form_assigned_admin_id,
        "form_assigned_admin": (
            assigned_admin.name if assigned_admin else None
        ),

        "created_at": form.created_at,
    }





async def get_customer_detail_for_admin(
    db,
    customer_id: int
):
    customer = await db.get(Customer, customer_id)

    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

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
        .where(CustomerService.customer_id == customer_id)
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
        .where(CustomerForm.customer_id == customer_id)
        .order_by(CustomerForm.created_at.desc())
    )

    form_result = await db.execute(form_stmt)
    forms = form_result.all()

    total_forms = len(forms)

    return {
        "id": customer.id,
        "name": customer.name,
        "email": customer.email,
        "phone": customer.phone,
        "address": customer.address,
        "city": customer.city,
        "country": customer.country,
        "status": customer.account_status,
        "created_at": customer.created_at,

        "services": services,

        "estimation_forms": {
            "total": total_forms,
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


async def create_customer_by_org(
    db,
    payload,
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):

    org_id = admin_payload["company_id"]
    org = await db.get(Organization, org_id)

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    new_customer = Customer(
        name=f"{payload.FirstName} {payload.LastName}",
        email=payload.Email,
        phone=payload.Phone,
        city=payload.Location,

        organization_id=org.id,
        org_name=org.oname,

        role=4,
        account_status="active",
    )

    db.add(new_customer)
    await db.flush()

    await db.commit()
    await db.refresh(new_customer)

    customer_json = {
        "name": new_customer.name,
        "email": new_customer.email,
        "phone": new_customer.phone,
        "city": new_customer.city,
        "account_status": new_customer.account_status
    }
    pinecone_records = json_bytes_to_records(
        json.dumps(customer_json).encode(),
        new_customer.id
    )

    for record in pinecone_records:
        record["customer_id"] = str(new_customer.id)
        record["org_id"] = str(org.id)

    pinecone_jobs = [{
        "user_id": str(new_customer.id),
        "records": pinecone_records,
        "org_id": org.id,
    }]

    if background_tasks is not None:
        background_tasks.add_task(
            _upload_customer_records_bulk_sync,
            pinecone_jobs
        )
    else:
        _upload_customer_records_bulk_sync(pinecone_jobs)

    return {
        "message": "Customer created successfully",
        "customer_id": new_customer.id
    }


async def create_customer_by_admin(
    db,
    payload,
    admin_payload,
    background_tasks: Optional[BackgroundTasks] = None
):

    org_id = admin_payload["company_id"]
    org = await db.get(Organization, org_id)

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    new_customer = Customer(
        name=f"{payload.FirstName} {payload.LastName}",
        email=payload.Email,
        phone=payload.Phone,
        city=payload.Location,

        organization_id=org.id,
        org_name=org.oname,

        role=4,
        account_status="active",
    )

    db.add(new_customer)
    await db.flush()

    await db.commit()
    await db.refresh(new_customer)

    customer_json = {
        "name": new_customer.name,
        "email": new_customer.email,
        "phone": new_customer.phone,
        "city": new_customer.city,
        "account_status": new_customer.account_status
    }

    pinecone_records = json_bytes_to_records(
        json.dumps(customer_json).encode(),
        new_customer.id
    )

    for record in pinecone_records:
        record["customer_id"] = str(new_customer.id)
        record["org_id"] = str(org.id)

    pinecone_jobs = [{
        "user_id": str(new_customer.id),
        "records": pinecone_records,
        "org_id": org.id,
    }]

    if background_tasks is not None:
        background_tasks.add_task(
            _upload_customer_records_bulk_sync,
            pinecone_jobs
        )
    else:
        _upload_customer_records_bulk_sync(pinecone_jobs)

    return {
        "message": "Customer created successfully",
        "customer_id": new_customer.id
    }

async def delete_customer_form(db, form_ids: list[int], admin_payload):

    admin_org_id = admin_payload["company_id"]

    # 1. Fetch form
    if not admin_org_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    if not form_ids:
        raise HTTPException(status_code=400, detail="No form IDs provided")

    result = await db.execute(
        select(CustomerForm).where(
            CustomerForm.id.in_(form_ids),
            CustomerForm.organization_id == admin_org_id
        )
    )

    forms = result.scalars().all()

    if not forms:
        raise HTTPException(status_code=404, detail="No valid forms found")

    deleted_ids = []

    try:
        for form in forms:
            await db.delete(form)
            deleted_ids.append(form.id)

        await db.commit()

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete forms. Please try again."
        )

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_form_ids": deleted_ids,
        "message": f"{len(deleted_ids)} forms deleted successfully"
    }


async def get_lead_form_list(
    db,
    admin_payload,
    page: int = 1,
    page_size: int = 20
):
    org_id = admin_payload["company_id"]


    total_query = await db.execute(
        select(func.count(Lead.id))
        .where(Lead.organization_id == org_id)
    )
    total_records = total_query.scalar()

    offset = (page - 1) * page_size

    stmt = (
        select(Lead)
        .where(Lead.organization_id == org_id)
        .order_by(Lead.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )

    result = await db.execute(stmt)
    leads = result.scalars().all()

    response = []
    for lead in leads:
        response.append({
            "id": lead.id,
            "name": lead.name,
            "email": lead.email,
            "phone": lead.phone,
            "title": lead.title,
            "priority": lead.priority,
            "service_name": lead.service_name,
            "created_at": lead.created_at,
            "form_status": lead.form_status,
            "assigned_admin": lead.form_assigned_admin
        })

    return {
        "page": page,
        "page_size": page_size,
        "total": total_records,
        "total_pages": (total_records + page_size - 1) // page_size,
        "data": response
    }


async def assign_lead_to_admin(db, lead_id: int, admin_payload):

    admin_id = admin_payload["user_id"]
    admin_email = admin_payload["sub"]
    org_id = admin_payload["company_id"]

    lead = await db.get(Lead, lead_id)

    if not lead or lead.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Lead not found")

    #  Already assigned check
    if lead.form_status == "working":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Lead already assigned"
        )

    #  Assign Lead
    lead.form_assigned_admin_id = admin_id
    lead.form_assigned_admin = admin_email
    lead.form_status = "working"

    await db.commit()
    await db.refresh(lead)

    return {
        "message": "Lead successfully assigned",
        "lead_id": lead.id,
        "status": lead.form_status
    }



async def resolve_lead_by_admin(db, lead_id: int, admin_payload):

    admin_id = admin_payload["user_id"]

    lead = await db.get(Lead, lead_id)
    admin = await db.get(Admin, admin_id)

    if not lead:
        raise HTTPException(status_code=404, detail="Form not found")
    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    #  Only assigned admin can resolve
    if lead.form_assigned_admin_id != admin_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned to this form"
        )

    if lead.form_status != "resolved":
        lead.form_status = "resolved"
        admin.queries_solved_count = (admin.queries_solved_count or 0) + 1

    db.add(lead)
    db.add(admin)
    await db.commit()

    return {
        "message": "Form successfully resolved",
        "form_id": lead.id,
        "status": "resolved"
    }



async def get_single_lead_detail(db, lead_id: int, admin_payload):

    org_id = admin_payload["company_id"]

    stmt = (
        select(Lead, Admin)
        .outerjoin(Admin, Lead.form_assigned_admin_id == Admin.id)
        .where(Lead.id == lead_id)
    )

    result = await db.execute(stmt)
    row = result.one_or_none()

    if not row:
        raise HTTPException(status_code=404, detail="Lead not found")

    lead, assigned_admin = row

    if lead.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Lead not found")

    return {
        "id": lead.id,

        "name": lead.name,
        "email": lead.email,
        "phone": lead.phone,

        "query": lead.query,
        "title": lead.title,
        "description": lead.description,
        "issue": lead.issue,
        "priority": lead.priority,
        "service_name": lead.service_name,
        "ai_reply": lead.ai_reply,
        "form_status": lead.form_status,
        "form_assigned_admin_id": lead.form_assigned_admin_id,
        "form_assigned_admin": (
            assigned_admin.name if assigned_admin else None),

        "created_at": lead.created_at,
    }


async def delete_customer_lead(
    db,
    lead_ids: list[int],
    admin_payload
):
    admin_org_id = admin_payload.get("company_id")

    if not admin_org_id:
        raise HTTPException(status_code=401, detail="Invalid token")



    result = await db.execute(
        select(Lead).where(
            Lead.id.in_(lead_ids),
            Lead.organization_id == admin_org_id
        )
    )

    leads = result.scalars().all()

    if not leads:
        raise HTTPException(status_code=404, detail="No valid leads found")

    deleted_ids = []

    try:
        for lead in leads:
            await db.delete(lead)
            deleted_ids.append(lead.id)

        await db.commit()

    except SQLAlchemyError:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to delete leads. Please try again."
        )

    return {
        "success": True,
        "deleted_count": len(deleted_ids),
        "deleted_lead_ids": deleted_ids,
        "message": f"{len(deleted_ids)} leads deleted successfully"
    }
