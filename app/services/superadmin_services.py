import asyncio
from typing import List

from fastapi.responses import  RedirectResponse
from app.models.admin_model import Admin
from sqlalchemy import func
from app.models.customer_model import Customer
from app.services.chatbot_services import delete_customer_vectors_sync
from app.services.issue_services import delete_all_issues_by_org
from app.utils.email_sender import  send_organization_deleted_email, send_verification_email
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import BackgroundTasks, HTTPException,status
from app.models.superadmin_model import SuperAdmin
from app.models.org_model import Organization
from app.core.security import create_email_token, decode_email_token, validate_password, verify_password, create_access_token, hash_password

from app.schemas.superadmin_schema import OrganizationCreate, OrganizationUpdate

#  Login
async def superadmin_login(db: AsyncSession, email: str, password: str):
    result = await db.execute(
        select(SuperAdmin).where(SuperAdmin.email == email)
    )
    user = result.scalar_one_or_none()

    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(status_code=403, detail="Invalid credentials")
    
    if user.role != 1:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admin is allowed to login here"
        )

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        company_id=None,
        role=user.role
    )

    return {
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
    }




async def create_organization(
    db: AsyncSession,
    payload: OrganizationCreate,
    superadmin_payload,
    background_tasks: BackgroundTasks
):
    superadmin_id = superadmin_payload.get("user_id")

    result = await db.execute(
        select(Organization).where(Organization.email == payload.email)
    )
    existing_org = result.scalar_one_or_none()

    if existing_org:
        raise HTTPException(
            status_code=400,
            detail="Organization with this email already exists"
        )

    
    org = Organization(
        super_admin_id=superadmin_id,
        oname=payload.oname,
        email=payload.email,
        phone_no=payload.phone_no,
        location=payload.location.strip() if payload.location else None,
        website=payload.website.strip() if payload.website else None,
        description=payload.description.strip() if payload.description else None,

    
        hashed_password=None,

        role=2,
        is_active=True,

    
        is_verified=False
  
    )

    db.add(org)
    await db.commit()
    await db.refresh(org)

    token = create_email_token(payload.email)

    send_verification_email(
        email=org.email,
        token=token,
        background_tasks=background_tasks
    )

    return {
        "success": True,
        "message": "Organization created successfully. Verification email has been sent."
    }



async def verify_email_service(db, token: str):

    email = decode_email_token(token)

    if not email:
        raise HTTPException(status_code=400, detail="Invalid token")

    result = await db.execute(
        select(Organization).where(Organization.email == email)
    )
    org = result.scalar_one_or_none()

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    if org.is_verified:
        return {"message": "Email already verified"}

    org.is_verified = True
    await db.commit()

    return RedirectResponse(
            url=f"https://xperiential.io/create-new-password?token={token}"
            # url=f"https://voice-agent-transcript.netlify.app/create-new-password?token={token}"
        )


async def set_password_service(db, token: str, password: str, confirm_password: str):

    email = decode_email_token(token)

    if not email:
        raise HTTPException(status_code=400, detail="Invalid token")

    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Password and confirm password must be the same")

    validate_password(password)

    result_org = await db.execute(
        select(Organization).where(Organization.email == email)
    )
    org = result_org.scalar_one_or_none()

    if org:
        if not org.hashed_password:
            if not org.is_verified:
                raise HTTPException(status_code=400, detail="Org email not verified")

            org.hashed_password = hash_password(password)
            await db.commit()

            return {"message": "Organization password set successfully"}

        else:
            result_admin = await db.execute(
                select(Admin).where(Admin.email == email)
            )
            admin = result_admin.scalar_one_or_none()

            if not admin:
                raise HTTPException(status_code=404, detail="Admin not found")

            if not admin.is_verified:
                raise HTTPException(status_code=400, detail="Admin email not verified")

            if admin.hashed_password:
                raise HTTPException(status_code=400, detail="Admin password already set")

            admin.hashed_password = hash_password(password)
            await db.commit()

            return {"message": "Admin password set successfully"}

    result_admin = await db.execute(
        select(Admin).where(Admin.email == email)
    )
    admin = result_admin.scalar_one_or_none()

    if not admin:
        raise HTTPException(status_code=404, detail="User not found")

    if not admin.is_verified:
        raise HTTPException(status_code=400, detail="Admin email not verified")

    if admin.hashed_password:
        raise HTTPException(status_code=400, detail="Password already set")

    admin.hashed_password = hash_password(password)
    await db.commit()

    return {"message": "Admin password set successfully"}
    
async def edit_organization(
    db: AsyncSession,
    payload:  List[OrganizationUpdate],
    superadmin_payload
):
    superadmin_id = superadmin_payload.get("user_id")

    updated_orgs = []
    errors = []
    for org_data in payload:

        result = await db.execute(
            select(Organization).where(Organization.id == org_data.org_id)
        )
        org = result.scalar_one_or_none()

        if not org:
            errors.append({
                "org_id": org_data.org_id,
                "error": "Organization not found"
            })
            continue

        if org.super_admin_id != superadmin_id:
            errors.append({
                "org_id": org_data.org_id,
                "error": "Not authorized"
            })
            continue

        if org_data.email and org_data.email != org.email:
            email_check = await db.execute(
                select(Organization).where(
                    Organization.email == org_data.email,
                    Organization.id != org_data.org_id
                )
            )
            existing_email = email_check.scalar_one_or_none()
            if existing_email:
                errors.append({
                    "org_id": org_data.org_id,
                    "error": "Email already exists"
                })
                continue

        update_data = org_data.dict(exclude_unset=True)

        for key, value in update_data.items():
            if key != "org_id":
                setattr(org, key, value)

        updated_orgs.append(org_data.org_id)

    await db.commit()

    return {
        "success": True,
        "updated_count": len(updated_orgs),
        "updated_org_ids": updated_orgs,
        "errors": errors
    }

#  Toggle Organization
async def toggle_organization(db, org_id: int):
    org = await db.get(Organization, org_id)
    if not org:
        raise HTTPException(404, "Org not found")

    org.is_active = not org.is_active
    await db.commit()
    return org

async def delete_organization(db, org_ids: list[int], background_tasks: BackgroundTasks):

    if not org_ids:
        raise HTTPException(status_code=400, detail="Organization not Exits")

    result = await db.execute(
        select(Organization).where(Organization.id.in_(org_ids))
    )
    organizations = result.scalars().all()

    if not organizations:
        raise HTTPException(status_code=404, detail="No organizations found")

    deleted_count = 0

    for org in organizations:
        org_email = org.email
        org_name = org.oname
        try:
            await asyncio.to_thread(delete_all_issues_by_org, org.id)
            result = await db.execute(
                select(Customer).where(Customer.organization_id == org.id)
            )
            customers = result.scalars().all()

    
            for customer in customers:

                background_tasks.add_task(
                    delete_customer_vectors_sync,
                    customer.id
                )

                await db.delete(customer)
            

        except Exception as e:
            print(f"Pinecone cleanup failed for org {org.id}: {e}")
            continue

        await db.delete(org)
        deleted_count += 1

        send_organization_deleted_email(
            org_name=org_name,
            org_email=org_email,
            background_tasks=background_tasks
        )

    await db.commit()
    return {
        "success": True,
        "deleted_count": deleted_count,
        "message": f"{deleted_count} organizations deleted successfully"
    }

async def get_org_details(db, org_id: int):
    org = await db.get(Organization, org_id)

    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    result = await db.execute(
    select(Admin)
    .where(Admin.organization_id == org_id)
    .where(Admin.role.in_([3])) 
    .limit(3)
)

    admins = result.scalars().all()

    admin_list = [
        {
            "name": admin.name,
            "email": admin.email,
            "phone": admin.phone_no
        }
        for admin in admins
    ]

    return {
        "id": org.id,
        "name": org.oname,
        "email": org.email,
        "phone_no": org.phone_no,
        "location": org.location,
        "website": org.website,
        "description": org.description,
        "chatbot_link": org.chatbot_link,
        "is_active": org.is_active,
        "created_at": org.created_at,


        "admins": admin_list
    }

async def get_organization_list(
    db,
    superadmin_payload: int,
    page: int = 1,
    page_size: int = 20
    ):

    superadmin_id = superadmin_payload.get("user_id")

    offset = (page - 1) * page_size

    count_result = await db.execute(
        select(func.count())
        .select_from(Organization)
        .where(Organization.super_admin_id == superadmin_id)
    )
    total_records = count_result.scalar()

    result = await db.execute(
        select(
            Organization.id,
            Organization.oname,
            Organization.description,
            Organization.email,
            Organization.location
        )
        .where(Organization.super_admin_id == superadmin_id)
        .order_by(Organization.id.desc())
        .offset(offset)
        .limit(page_size)
    )
    orgs = result.all()
    
    data = [
            {
                "id": org.id,
                "name": org.oname,
                "email": org.email,
                "description":org.description,
                "location": org.location
            }
            for org in orgs
        ]

    return {
            "total": total_records,
            "page": page,
            "page_size": page_size,
            "total_pages": (total_records + page_size - 1) // page_size,
            "items": data
        }
