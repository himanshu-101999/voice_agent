import json
from fastapi import HTTPException, BackgroundTasks
from pinecone import Pinecone, ServerlessSpec
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.core.config import Settings
from app.models.users_model import User
from app.models.company_model import Company
from app.core.security import hash_password
from app.core.email_utils import generate_random_password, send_email, build_html_email

INDEX_NAMES = "transcriptfile"
pc = Pinecone(api_key=Settings.PINECONE_API_KEY)


async def create_customer_service(db: AsyncSession, customer_name: str, customer_email: str,company_id: int,background_tasks: BackgroundTasks):
    result = await db.execute(select(User).where(User.name == customer_name,User.company_id==company_id))
    existing_company = result.scalars().first()
    if existing_company:
        raise HTTPException(
            status_code=400,
            detail=f"Customer name '{customer_name}' already exists."
        )

    result = await db.execute(select(User).where(User.email == customer_email))
    existing_email = result.scalars().first()
    if existing_email:
        raise HTTPException(
            status_code=400,
            detail=f"Email '{customer_email}' is already linked to another company ."
        )

    password = generate_random_password()
    new_company = User(
        name=customer_name,
        email=customer_email,
        hashed_password=hash_password(password),
        role="user",
        company_id=company_id
        )
    db.add(new_company)
    await db.commit()
    await db.refresh(new_company)

    subject = f"Customer Login Credentials for {customer_name}"
    body = f"""
    Hello {customer_name} Admin,

    Here are your login credentials:

    Email: {customer_email}
    Password: {password}

    Login here: https://xperiential.io/

    Please change your password after login.

    Regards,
    Support Team
    """
    
   
    html_body = build_html_email(
        title=f"Customer Login Credentials - {customer_name}",
        subtitle=f"Hello {customer_name}, your account credentials are ready.",
        sections=[
            ("Email", customer_email),
            ("Password", password),
        ],
        cta_url="https://xperiential.io/",
        cta_text="Login Now"
    )

    background_tasks.add_task(send_email, customer_email, subject, body, html_body)



    return {
        "status": "created",
        "company_id": new_company.company_id,
        "message": f"New Customer '{customer_name}' created successfully.",
        "customer_email": customer_email
    }

async def get_all_customer_service(db: AsyncSession, current_user: User):

    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Only admin can access customers")

    query = select(User).where(User.role == "user")

    if current_user.company_id is not None:
        query = query.where(User.company_id == current_user.company_id)

    result = await db.execute(query)
    customers = result.scalars().all()

    if not customers:
        return []

    response = [
        {
            "id": user.id,
            "name": user.name,
            "email": user.email
        }
        for user in customers
    ]

    return response


async def delete_customer_service(db: AsyncSession, current_user: User, customer_id: int):


    result = await db.execute(select(User).where(User.id == customer_id, User.role == "user"))
    customer = result.scalars().first()

    if not customer:
        raise HTTPException(status_code=404, detail=f"Customer with ID {customer_id} not found or not a customer.")

    if current_user.role == "admin" and customer.company_id != current_user.company_id:
        raise HTTPException(status_code=403, detail="You cannot delete a customer from another company.")

    await db.delete(customer)
    await db.commit()

    return {
        "id": customer.id,
        "name": customer.name,
        "email": customer.email,
    }



def extract_main_text(file_bytes: bytes) -> str:
    """
    Extract ONLY the 'text' field from transcript JSON
    """
    try:
        data = json.loads(file_bytes.decode("utf-8"))
        return data.get("text", "").strip()
    except Exception:
        return ""


def upsert_in_batches(index, vectors, batch_size: int = 25):
    for i in range(0, len(vectors), batch_size):
        batch = vectors[i:i + batch_size]
        index.upsert(vectors=batch)


def ensure_index():
    if not pc.has_index(INDEX_NAMES):
        pc.create_index(
            name=INDEX_NAMES,
            dimension=3072,
            metric="cosine",
            spec=ServerlessSpec(
                cloud="aws",
                region="us-east-1"
            )
        )
