from datetime import datetime
import json
import re
import uuid

from openai import OpenAI
import pandas as pd
from requests import Session
import io
from PyPDF2 import PdfReader
from docx import Document
from app.core.auth import detect_issue_type
from app.services.chatbot_services import generate_embedding
from app.services.pincorn_issus import upload_vectors_to_pinecone
from sqlalchemy import func
from sqlalchemy.future import select
from fastapi import HTTPException
from app.core.email_utils import send_email, build_html_email
from app.models.admin_model import Admin
from app.models.customer_model import Customer, CustomerAiSummary,CustomerForm,Lead
from app.models.org_model import Organization
from app.core.security import create_access_token, create_customer_token, normalize_phone
from app.utils.chatbot_jwt import (
    create_chatbot_verification_token,
    decode_chatbot_verification_token,
)
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.schemas.chatbot_customer_schema import (EscalationFormSchema,LeadCreateSchema)


from pinecone import Pinecone
pc = Pinecone(api_key=settings.PINECONE_API_KEY)
client = OpenAI(api_key=settings.OPENAI_API_KEY)


def normalize_phone(phone: str):
    return re.sub(r"\D", "", phone) if phone else None
def normalize_text(text: str):
    if not text:
        return None
    return " ".join(text.strip().lower().split())

async def verify_customer_service(db, payload):

    normalized_name = normalize_text(payload.name)
    normalized_email = payload.email.strip().lower() if payload.email else None
    normalized_phone = normalize_phone(payload.phone)

    result = await db.execute(
        select(Customer).where(
            func.lower(
            func.regexp_replace(Customer.name, r'\s+', ' ', 'g')
        ) == normalized_name,
            func.lower(Customer.email) == normalized_email,
            func.replace(Customer.phone, "-", "") == normalized_phone,
            Customer.organization_id == payload.org_id
        ).order_by(Customer.id.desc())
    )

    customer = result.scalars().first()

    if not customer:
        raise HTTPException(
            status_code=404,
            detail="Customer not found. Please ask the organization to register you first."
        )
    last_session_data = await get_last_session_chats(
        db=db,
        customer_id=customer.id
    )

    return {
        "status": "verified",
        "verified": True,
        "customer_id": customer.id,
        "name": customer.name,
        "org_id": customer.organization_id,
        "message": f"Thank you for verifying your details, {customer.name}! I’m here to help you. You can chat with me in English, Portuguese (Brazil), or Spanish. How can I assist you today?",
        "last_session": last_session_data,
        "token": create_chatbot_verification_token(customer.email, customer.organization_id),
    }


async def auto_verify_customer_service(db: AsyncSession, token: str, org_id: int):
    payload = decode_chatbot_verification_token(token)
    if not payload:
        return {"verified": False}

    token_email = (payload.get("email") or "").strip().lower()
    token_org_id = payload.get("org_id")

    if not token_email or token_org_id != org_id:
        return {"verified": False}

    result = await db.execute(
        select(Customer).where(
            func.lower(Customer.email) == token_email,
            Customer.organization_id == org_id
        ).order_by(Customer.id.desc())
    )
    customer = result.scalars().first()

    if not customer:
        return {"verified": False}

    last_session_data = await get_last_session_chats(
        db=db,
        customer_id=customer.id
    )

    return {
        "verified": True,
        "customer_id": customer.id,
        "name": customer.name,
        "org_id": customer.organization_id,
        "message": f"Welcome back, {customer.name}! How can I assist you today?",
        "last_session": last_session_data,
    }


from fastapi import BackgroundTasks

async def create_escalation_form_service(
    db: AsyncSession,
    payload: EscalationFormSchema,
    background_tasks: BackgroundTasks
):
    org = await db.get(Organization, payload.org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    
    title = payload.form_title or ""
    description = ""

    if payload.form_description and isinstance(payload.form_description, dict):
        description = str(payload.form_description.get("issue", ""))


    detected_type = await detect_issue_type(title, description)

    form = CustomerForm(
        customer_id=payload.customer_id,
        organization_id=org.id,
        organization_name=org.oname,
        form_title=payload.form_title,
        form_description=payload.form_description,
        form_status="new",
        form_ai_agent_assistant_notes=payload.Ai_agent_solution,
        form_assigned_admin_id=None,
        form_assigned_admin=None,
        ai_detected_type=detected_type   
    )

    db.add(form)
    await db.commit()
    await db.refresh(form)

    result = await db.execute(
        select(Admin.email).where(Admin.organization_id == org.id)
    )
    admin_emails = result.scalars().all()

    if admin_emails:
        customer_name = None
        customer = await db.get(Customer, payload.customer_id)
        if customer:
            customer_name = customer.name
        background_tasks.add_task(
            send_escalation_notification_email,
            admin_emails,
            org.oname,
            payload.customer_id,
            customer_name,
            payload.form_title,
            payload.form_description,
            payload.Ai_agent_solution
        )

    return {
        "message": "Your request has been submitted successfully. Our team will get back to you soon.",
        "form_id": form.id
    }




async def send_escalation_notification_email(
    admin_emails: list[str],
    organization_name: str,
    customer_id: int | None,
    customer_name: str | None,
    form_title: str,
    form_description: dict | None = None,
    ai_agent_solution: str | None = None
):
    admin_login_url = "https://xperiential.io/"
    subject = f"New Escalation - {organization_name}"

    description_text = ""
    chat_summary_text = "N/A"
    if isinstance(form_description, dict):
        description_text = (
            form_description.get("Query_description")
            or form_description.get("query_description")
            or form_description.get("query")
            or form_description.get("description")
            or form_description.get("form_description")
            or next(
                (
                    str(v)
                    for v in form_description.values()
                    if isinstance(v, (str, int, float)) and str(v).strip()
                ),
                ""
            )
        )
        chat_summary_text = (
            form_description.get("What_AI_Replied")
            or form_description.get("what_ai_replied")
            or form_description.get("ai_reply")
            or form_description.get("chat_summary")
            or form_description.get("ai_and_user_chat_summary")
            or form_description.get("summary")
            or "N/A"
        )

    if not description_text:
        description_text = "N/A"

    if ai_agent_solution and chat_summary_text == "N/A":
        chat_summary_text = ai_agent_solution

    if not customer_name:
        customer_name = "Non-verified customer"

    body = f"""Hello,

New escalation has been submitted.

Organization: {organization_name}
Customer ID: {customer_id or "N/A"}
Customer Name: {customer_name}
Issue Title: {form_title or "N/A"}

Description:
{description_text}

What AI Replied:
{chat_summary_text}

Admin Login:
{admin_login_url}

Please review and take action from the admin panel.

Regards,
Support System"""
    html_body = build_html_email(
        title="New Escalation",
        subtitle="A customer escalation form has been submitted.",
        sections=[
            ("Organization", organization_name),
            ("Customer ID", str(customer_id or "N/A")),
            ("Customer Name", customer_name),
            ("Issue Title", form_title or "N/A"),
            ("Description", description_text),
            ("What AI Replied", chat_summary_text),
        ],
        cta_url=admin_login_url,
        cta_text="Open Admin Panel"
    )

    for email in admin_emails:
        await send_email(email, subject, body, html_body)



async def generate_and_save_summary_on_chat_end(
    db: AsyncSession,
    customer_id: int,
    form_id: int,
    conversation_text: str
):


    result = await db.execute(
        select(Customer).where(Customer.id == customer_id)
    )
    customer = result.scalar_one_or_none()

    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    form_result = await db.execute(
        select(CustomerForm).where(CustomerForm.id == form_id)
    )
    form = form_result.scalar_one_or_none()

    if not form:
        raise HTTPException(status_code=404, detail="Form not found")

    prompt = f"""
Generate a clean and professional summary of the conversation.

IMPORTANT:
Return ONLY valid JSON.
Do not add explanations or markdown.

JSON format:
{{
 "topic": "short topic of conversation",
 "summary": "clear summary of conversation"
}}

Conversation:
{conversation_text}
"""

    completion = client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        response_format={"type": "json_object"},  
        messages=[
            {"role": "system", "content": "You summarize customer support conversations."},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )

    ai_response = completion.choices[0].message.content.strip()

    try:
        summary_json = json.loads(ai_response)
    except Exception:
        try:
            json_match = re.search(r'\{.*\}', ai_response, re.DOTALL)
            if not json_match:
                raise ValueError("No JSON found")
            summary_json = json.loads(json_match.group())
        except Exception:
            raise HTTPException(
                status_code=500,
                detail=f"LLM returned invalid JSON: {ai_response}"
            )

    new_summary = {
        "summary_id": int(datetime.utcnow().timestamp()),
        "topic": summary_json.get("topic"),
        "summary": summary_json.get("summary"),
        "created_at": datetime.utcnow().isoformat()
    }

    existing_result = await db.execute(
        select(CustomerAiSummary).where(
            CustomerAiSummary.customer_id == customer_id,
            CustomerAiSummary.form_id == form_id
        )
    )

    existing_record = existing_result.scalar_one_or_none()

    if existing_record:

        summaries = existing_record.summary_text.get("summaries", [])

        summaries.append(new_summary)

        existing_record.summary_text = {
            "summaries": summaries
        }

        await db.commit()
        await db.refresh(existing_record)

        return existing_record

    summary_record = CustomerAiSummary(
        form_id=form.id,
        customer_id=customer.id,
        customer_name=customer.name,
        organization_id=customer.organization_id,
        organization_name=customer.org_name,
        summary_text={
            "summaries": [new_summary]
        }
    )

    db.add(summary_record)

    await db.commit()
    await db.refresh(summary_record)

    return summary_record

from sqlalchemy.orm.attributes import flag_modified
async def save_customer_chat_history(
    db: AsyncSession,
    customer_id: int,
    user_message: str,
    bot_response: str,
    new_session: bool = False
):

    result = await db.execute(
        select(Customer).where(Customer.id == customer_id)
    )
    customer = result.scalar_one_or_none()

    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    if not customer.history:
        customer.history = {"sessions": []}

    sessions = customer.history.get("sessions", [])

    if new_session or not sessions:

        if sessions:
            session_id = sessions[-1]["session_id"] + 1
        else:
            session_id = 1

        new_session_obj = {
            "session_id": session_id,
            "chats": []
        }

        sessions.append(new_session_obj)

    current_session = sessions[-1]

    current_session["chats"].append({
        "user": user_message,
        "bot": bot_response
    })

    current_session["chats"] = current_session["chats"][-3:]

    customer.history["sessions"] = sessions

    flag_modified(customer, "history")

    await db.commit()
    await db.refresh(customer)

    return {
        "session_id": current_session["session_id"],
        "answer": current_session["chats"]
    }

async def get_last_session_chats(
    db: AsyncSession,
    customer_id: int
):

    result = await db.execute(
        select(Customer).where(Customer.id == customer_id)
    )
    customer = result.scalar_one_or_none()
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found")

    if not customer.history:
        return {
            "session_id": None,
            "chats": []
        }
    sessions = customer.history.get("sessions", [])
    if not sessions:
        return {
            "session_id": None,
            "chats": []
        }

    last_session = sessions[-1]

    chats = last_session.get("chats", [])

    return {
        "session_id": last_session.get("session_id"),
        "chats": chats[-3:]
    }

async def get_summary_by_form_service(db: AsyncSession, form_id: int):

    result = await db.execute(
        select(CustomerAiSummary).where(CustomerAiSummary.form_id == form_id)
    )
    summary = result.scalar_one_or_none()

    if not summary:
        raise HTTPException(status_code=200, detail="No AI summary found for this form")

    return {
        "summary_id": summary.id,
        "form_id": summary.form_id,
        "summary_text": summary.summary_text,
        "created_at": summary.created_at
    }

async def create_lead_from_form_service(
    db: AsyncSession,
    payload: LeadCreateSchema,
    background_tasks: BackgroundTasks
):
    org = await db.get(Organization, payload.org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    title = payload.title or ""
    description = f"{payload.description or ''} {payload.query or ''}"

    
    detected_type = await detect_issue_type(title, description)
    
    lead = Lead(
        organization_id=org.id,
        name=payload.name,
        phone=payload.phone,
        email=payload.email,
        query=payload.query,
        title=payload.title,
        service_name=payload.service_name,
        description=payload.description,
        priority=payload.priority,
        form_status="new" ,
        ai_detected_type=detected_type
    )
    db.add(lead)
    await db.commit()
    await db.refresh(lead)

    result = await db.execute(
        select(Admin.email).where(Admin.organization_id == org.id)
    )
    admin_emails = result.scalars().all()

    if admin_emails:
        background_tasks.add_task(
            send_lead_notification_email,
            admin_emails,
            org.oname,
            lead.id,
            payload.title,
            payload.priority,
            payload.name,
            payload.email,
            payload.phone,
            payload.query,
            payload.service_name,
            payload.description
        )

    return {
        "message": "Customer form submitted successfully",
        "lead_id": lead.id,
        "organization_id": org.id,
    }


async def send_lead_notification_email(
    admin_emails: list[str],
    organization_name: str,
    lead_id: int,
    lead_title: str | None,
    priority: str | None,
    name: str | None = None,
    email: str | None = None,
    phone: str | None = None,
    query: str | None = None,
    service_name: str | None = None,
    description: str | None = None
):
    admin_login_url = "https://xperiential.io/"
    subject = f"New Lead - {organization_name}"

    body = f"""Hello,

New lead has been submitted.

Organization: {organization_name}
Lead ID: {lead_id}
Lead Name: {name or "N/A"}
Email: {email or "N/A"}
Phone: {phone or "N/A"}
Issue Title: {lead_title or "N/A"}
Service: {service_name or "N/A"}
Priority: {priority or "N/A"}

Description:
{description or "N/A"}

Customer Query:
{query or "N/A"}

Admin Login:
{admin_login_url}

Please review and take action from the admin panel.

Regards,
Support System"""
    html_body = build_html_email(
        title="New Lead",
        subtitle="A new lead form has been submitted.",
        sections=[
            ("Organization", organization_name),
            ("Lead ID", str(lead_id)),
            ("Lead Name", name or "N/A"),
            ("Email", email or "N/A"),
            ("Phone", phone or "N/A"),
            ("Issue Title", lead_title or "N/A"),
            ("Service", service_name or "N/A"),
            ("Priority", priority or "N/A"),
            ("Description", description or "N/A"),
            ("Customer Query", query or "N/A"),
        ],
        cta_url=admin_login_url,
        cta_text="Open Admin Panel"
    )

    for email in admin_emails:
        await send_email(email, subject, body, html_body)



def split_text(text: str, chunk_size: int = 500):
    return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]

def extract_text_from_file(file_bytes: bytes, filename: str):
    filename = filename.lower()

    if filename.endswith(".txt"):
        return file_bytes.decode("utf-8", errors="ignore")

    elif filename.endswith(".pdf"):
        pdf = PdfReader(io.BytesIO(file_bytes))
        text = ""

        for page in pdf.pages:
            text += page.extract_text() or ""

        return text

    elif filename.endswith(".docx"):
        doc = Document(io.BytesIO(file_bytes))
        return "\n".join([para.text for para in doc.paragraphs])

    elif filename.endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_bytes))
        return df.to_string(index=False)

    elif filename.endswith(".xlsx") or filename.endswith(".xls"):
        df = pd.read_excel(io.BytesIO(file_bytes))
        return df.to_string(index=False)
    
    elif filename.endswith(".json"):
        data = json.loads(file_bytes.decode("utf-8"))

        return json.dumps(data, indent=2)

    else:
        raise ValueError("Unsupported file type")

# ---------------- FILE UPLOAD LOGIC ----------------
async def process_file_upload(file_bytes: bytes,filename:str, org_id: int):

    text = extract_text_from_file(file_bytes, filename)


    chunks = split_text(text)

    session_id = str(uuid.uuid4())
    namespace = f"{org_id}_session_{session_id}"

    vectors = []

    for i, chunk in enumerate(chunks):

        embedding = generate_embedding(chunk)

        vectors.append({
            "id": f"{session_id}-{i}",
            "values": embedding,
            "metadata": {
                "text": chunk,
                "type": "file_upload"
            }
        })

    upload_vectors_to_pinecone(vectors, namespace)

    return session_id


async def delete_session_data(org_id: int, session_id: str):

    namespace = f"{org_id}_session_{session_id}"

    index = pc.Index("issue")

    index.delete(delete_all=True, namespace=namespace)

    return True