import re
import pandas as pd
import json
from io import BytesIO
import asyncio
from fastapi import HTTPException,BackgroundTasks

from app.core.email_utils import send_email
from app.models.admin_model import Admin
from app.models.customer_model import Customer, CustomerForm, FormScenario, Lead
from app.models.customer_services_model import CustomerService
from app.services.chatbot_services import generate_embedding
from app.services.pincorn_issus import create_index_for_issue, upload_vectors_to_pinecone
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.bot_model import Bot, BotAccess
from sqlalchemy.future import select
from pinecone import Pinecone
from sqlalchemy import select, or_, and_
from sqlalchemy.orm import aliased

from app.core.config import settings
pc = Pinecone(api_key=settings.PINECONE_API_KEY)

async def create_bot(db: AsyncSession , bot_data,admin_id: int):
    bot = Bot(
        org_id=bot_data.org_id,
        admin_id=admin_id,   
        name=bot_data.name,
        type=bot_data.type,

    )

    db.add(bot)
    await db.commit()   
    await db.refresh(bot)

    return bot


async def get_bots(db: AsyncSession, user_id: int, org_id: int, role: int):

    AssignedByAdmin = aliased(Admin)

    result = await db.execute(
        select(
            Bot,
            BotAccess.assigned_by,
            AssignedByAdmin.name.label("assigned_by_name")
        )
        .outerjoin(
            BotAccess,
            and_(
                Bot.id == BotAccess.bot_id,
                BotAccess.user_id == user_id  
            )
        )
        .outerjoin(
            AssignedByAdmin,
            BotAccess.assigned_by == AssignedByAdmin.id
        )
        .where(
            Bot.org_id == org_id,
            or_(
                Bot.admin_id == user_id,   # owner
                BotAccess.user_id == user_id
            )
        )
        .order_by(Bot.id.desc())
    )

    rows = result.all()

    response = []

    for bot, assigned_by_id, assigned_by_name in rows:

        if bot.admin_id == user_id:
            assigned_by = "Self"

        elif assigned_by_id == user_id:
            assigned_by = "Self"

        else:
            assigned_by = assigned_by_name or "Unknown"

        response.append({
            "id": bot.id,
            "org_id": bot.org_id,
            "name": bot.name,
            "type": bot.type,
            "status": bot.status,
            "model_name": bot.model_name,
            "visibility": bot.visibility,
            "is_chatbot_link_enabled": bot.is_chatbot_link_enabled,
            "assigned_by": assigned_by,
            "admin_id": bot.admin_id
        })

    return response

async def get_single_bot(db: AsyncSession, bot_id: int):
    query = select(Bot).where(Bot.id == bot_id)

    result = await db.execute(query)
    bot = result.scalars().first()

    return bot




async def process_structured_upload(
    file_bytes,
    filename,
    org_id,
    bot_id,
    bot_type,
    background_tasks
):
    if filename.endswith(".json"):
        data = json.loads(file_bytes.decode("utf-8"))
        if isinstance(data, dict):
            data = [data]
        df = pd.DataFrame(data)

    elif filename.endswith(".csv"):
        df = pd.read_csv(BytesIO(file_bytes))

    else:
        df = pd.read_excel(BytesIO(file_bytes))

    if df.empty:
        raise HTTPException(400, "File is empty")

    df.columns = df.columns.astype(str).str.strip().str.replace(" ", "_")

    rows = df.to_dict(orient="records")

    background_tasks.add_task(
        upload_to_pinecone_background,
        org_id,
        bot_id,
        rows,
        bot_type
    )

    return {
        "message": "File uploaded successfully",
        "total_rows": len(rows),
        "bot_id": bot_id,
        "status": "processing in background"
    }


async def upload_to_pinecone_background(
    org_id,
    bot_id,
    rows,
    bot_type
):
    namespace = f"{org_id}_{bot_id}"

    batch = []
    batch_size = 50

    for i, row in enumerate(rows):
        text = "\n".join([f"{k}: {v}" for k, v in row.items()])

        embedding = await asyncio.to_thread(generate_embedding, text)

        batch.append({
            "id": f"{org_id}_{bot_id}_{i}",
            "values": embedding,
            "metadata": {
                "bot_id": str(bot_id),
                "organization_id": str(org_id),
                "type": bot_type,
                "text": text
            }
        })

        if len(batch) >= batch_size:
            await asyncio.to_thread(
                upload_vectors_to_pinecone,
                batch,
                namespace
            )
            batch = []

    if batch:
        await asyncio.to_thread(
            upload_vectors_to_pinecone,
            batch,
            namespace
        )



def convert_to_text(data):
    if isinstance(data, list):
        return "\n\n".join(
            [
                "\n".join([f"{k}: {v}" for k, v in item.items()])
                for item in data
            ]
        )
    
    elif isinstance(data, dict):
        return "\n".join([f"{k}: {v}" for k, v in data.items()])
    
    return ""

async def handle_workflow_trigger(req,background_tasks: BackgroundTasks,db = AsyncSession):


    if req.source_type == "escalation":
       
        data = await get_escalation_data(db=db, org_id=req.org_id)
        index_name = "issue"
        data_type = "admin"

    elif req.source_type == "lead":
      
        data = await get_lead_data(db=db, org_id=req.org_id)
        index_name = "issue"
        data_type = "admin"

    elif req.source_type == "customer_service":
        
        data = await get_customer_service_data(db=db, org_id=req.org_id)
        index_name = "issue"
        data_type = "admin"

    else:
        return {"error": "Invalid source type"}

    if not data:
        return {"error": "No data found"}

    total = 0

    for item in data:

        record_id = item.get("id")   

        text_data = convert_to_text(item)

        vector_id = f"{req.org_id}_{req.admin_id}_{req.bot_id}_{req.source_type}_{record_id}"

        metadata = {
            "organization_id": str(req.org_id),
            "admin_id": str(req.admin_id),  
            "bot_id": str(req.bot_id) if req.bot_id else None,
            "record_id": str(record_id),
            "source_type": req.source_type,
            "text": text_data,
            "type": data_type
        }
        background_tasks.add_task(
            store_in_pinecone_background,
            index_name,
            vector_id,
            text_data,
            metadata,
            req.org_id
        )

        total += 1
    if req.bot_id:
        

        result = await db.execute(
            select(Bot).where(Bot.id == req.bot_id)
        )
        bot = result.scalar_one_or_none()

        if bot:
            current_visibility = bot.visibility or []

            
            new_visibility = list(current_visibility)

            if req.source_type not in new_visibility:
                new_visibility.append(req.source_type)

            bot.visibility = new_visibility   
            await db.commit()
            await db.refresh(bot)


    return {
        "message": "Stored successfully",
        "total_vectors": total,
        "namespace": req.org_id
    }


# -------------------- ESCALATION DATA --------------------
async def get_escalation_data(db: AsyncSession, org_id: int):
    result = await db.execute(
        select(CustomerForm).where
        (CustomerForm.organization_id == int(org_id),
        CustomerForm.form_status == "handled_by_ai")
    )
    data_list = result.scalars().all()
    if not data_list:
        return []

    return [
        {
            "id": d.id, 
            "form_title": d.form_title,
            "form_description": str(d.form_description),
            "status": d.form_status,
            "assigned_admin": d.form_assigned_admin,
            "organization_id": d.organization_id,
   
        }
        for d in data_list
    ]


# -------------------- LEAD DATA --------------------
async def get_lead_data(db: AsyncSession, org_id: int):
    result = await db.execute(
        select(Lead).where
        (Lead.organization_id == int(org_id),
        Lead.form_status == "handled_by_ai")
    )
    data_list = result.scalars().all()

    if not data_list:
        return []

    return [
        {
            "id": d.id, 
            "name": d.name,
            "email": d.email,
            "phone": d.phone,
            "query": d.query,
            "title": d.title,
            "description": d.description,
            "priority": d.priority,
            "service_name": d.service_name,
            "organization_id": d.organization_id,

        }
        for d in data_list
    ]


# -------------------- CUSTOMER SERVICE DATA --------------------
async def get_customer_service_data(db: AsyncSession, org_id: int):
    result = await db.execute(
        select(CustomerService).where(CustomerService.organization_id == int(org_id))
    )
    data_list = result.scalars().all()

    if not data_list:
        return []

    return [
        {
            "id": d.id, 
            "customer_id": d.customer_id,
            "service_id": d.customer_service_id,
            "status": d.service_status,
            "price": d.price,
            "billing_cycle": d.billing_cycle,
            "organization_id": d.organization_id,

        }
        for d in data_list
    ]

async def delete_workflow_data(req, db: AsyncSession):

    index = pc.Index("issue")

    try:
        index.delete(
            filter={
                "organization_id": str(req.org_id),
                "admin_id": str(req.admin_id),  
                "source_type": req.source_type
            },
            namespace=str(req.org_id)
        )
        if req.bot_id:
            result = await db.execute(
                select(Bot).where(Bot.id == req.bot_id)
            )
            bot = result.scalar_one_or_none()

            if bot:
                current_visibility = bot.visibility or []

                if req.source_type in current_visibility:
                    new_visibility = [
                        v for v in current_visibility if v != req.source_type
                    ]

                    bot.visibility = new_visibility

                    await db.commit()
                    await db.refresh(bot)



        return {
            "message": f"{req.source_type} disconnected successfully",
            "deleted_from_namespace": req.org_id
        }

    except Exception as e:
        return {
            "error": str(e)
        }

async def delete_vector_from_pinecone(index_name, vector_id, namespace):
    try:
        index = pc.Index(index_name)

        index.delete(
            ids=[vector_id],
            namespace=str(namespace)
        )


    except Exception as e:
        print("Delete error:", str(e))

async def store_in_pinecone(index_name, vector_id, text, metadata, namespace):
    create_index_for_issue()

    embedding = generate_embedding(text)

    index = pc.Index(index_name)

    index.upsert(
        vectors=[
            {
                "id": vector_id,
                "values": embedding,
                "metadata": metadata
            }
        ],
        namespace=str(namespace)
    )

def store_in_pinecone_background(index_name, vector_id, text, metadata, namespace):
    try:
        asyncio.run(
            store_in_pinecone(
                index_name=index_name,
                vector_id=vector_id,
                text=text,
                metadata=metadata,
                namespace=namespace
            )
        )
    except Exception as e:
        print(f"Pinecone store failed: {e}")


prompt = f"""
    You are a highly reliable internal business assistant for organization admins.

    Your job is to answer strictly using the provided Context.

    =====================
    CORE BEHAVIOR RULES
    =====================

    1. ONLY use the provided Context. Never invent or assume missing data.
    2. If the answer exists in Context, you MUST answer it completely.
    3. NEVER say "no data" if partial or indirect data is available — instead, infer carefully from Context.
    4. Maintain continuity across questions:
    - If a follow-up question is asked, refer to the SAME context used previously.
    - Do NOT drop or forget earlier extracted information.

    5. When listing records (customers/issues/etc):
    - Always clearly present structured results
    - Use bullet points for multiple items

    6. IMPORTANT: Always preserve SOURCE AWARENESS:
    - If data comes from a dataset, record, or context chunk → mention it naturally
    - Example: "Based on the available records..." or "From the current dataset..."

    7. If multiple context chunks are used:
    - Merge intelligently
    - Remove duplicates
    - Keep answer concise but complete

    8. If the question is ambiguous:
    - Answer using best available context
    - Do NOT say "no context available" unless context is literally empty

    9. NEVER expose raw metadata or JSON unless explicitly asked

    10. Tone:
    - Natural, human, helpful
    - Not robotic
    - Not overly verbose
    11. NEVER include internal metadata like Dataset Category, Row ID, IDs, or system fields in the final answer.
    12. LANGUAGE PRIORITY (MANDATORY):
    - Detect language from ADMIN QUESTION only.
    - Final answer MUST be in ADMIN QUESTION language.
    - Do NOT switch language because Context, previous chats, or history contain another language.
    13. CONNECTED MODULE HANDLING :
    - If Escalation Form, Lead, or Customer Service modules are connected,
    include their data in answers when relevant.
    - If multiple modules have data:
    - Combine results
    - Clearly mention source (e.g., "From Escalation...", "From Lead...")
    - Do NOT ignore connected module data.

    ADD THIS IN RESPONSE FORMAT RULES:

    - If answer includes multiple modules:
    - Group results like:
        Escalation:
        Lead:
        Customer Service:
        
    =====================
    SMART FIELD MAPPING
    =====================
    Map fields intelligently if needed:
    - issue/problem/query → Issue
    - solution/steps/resolution → Resolution_Steps
    - owner/assignee/router → Router_Call
    - sla/time/eta → Suggestion_Time
    - severity/importance → Priority

    =====================
    RESPONSE FORMAT RULES
    =====================

    - Single answer → 1–2 lines
    - Multiple items → bullet points
    - Lists → clean, readable format

    - NEVER contradict previous answers
    - NEVER ignore earlier context  """


async def get_prompt(db, bot_id):
    result = await db.execute(
        select(Bot).where(Bot.id == bot_id)
    )

    bot = result.scalars().first()

    if bot and bot.system_prompt:
        return bot.system_prompt

    return prompt


async def update_bot_model_service(req, db: AsyncSession):
    try:
        result = await db.execute(
            select(Bot).where(Bot.id == req.bot_id)
        )
        bot = result.scalar_one_or_none()

        if not bot:
            return {"error": "Bot not found"}

        bot.model_name = req.model_name
        bot.is_chatbot_link_enabled = True

        await db.commit()
        await db.refresh(bot)

        return {
            "message": "Model updated successfully",
            "bot_id": bot.id,
            "model_name": bot.model_name,
        }

    except Exception as e:
        await db.rollback()
        return {"error": str(e)}
    
async def delete_bot_service(db: AsyncSession, bot_id: int, admin_id: int):
    
    stmt = select(Bot).where(
        Bot.id == bot_id,
        Bot.admin_id == admin_id  
    )

    result = await db.execute(stmt)
    bot = result.scalar_one_or_none()

    if not bot:
        raise HTTPException(
            status_code=404,
            detail="Bot not found or you don't have permission"
        )

    await db.delete(bot)
    await db.commit()

    return {"message": "Bot deleted successfully"}


async def get_admins_with_access_status(
    db: AsyncSession,
    bot_id: int,
    current_admin_id: int,
    org_id: int
):
    admins_stmt = select(Admin).where(
        Admin.organization_id == org_id,
        Admin.id != current_admin_id
    )

    admins_result = await db.execute(admins_stmt)
    admins = admins_result.scalars().all()

    access_stmt = select(BotAccess.user_id).where(
        BotAccess.bot_id == bot_id
    )

    access_result = await db.execute(access_stmt)
    assigned_user_ids = set(access_result.scalars().all())

    response = []

    for admin in admins:
        response.append({
            "id": admin.id,
            "bot_id": bot_id,
            "name": admin.name,
            "already_assigned": admin.id in assigned_user_ids
        })

    return response


async def get_customers_with_access_status(
    db: AsyncSession,
    bot_id: int,
    org_id: int
):
    customers_stmt = select(Customer).where(
        Customer.organization_id == org_id
    )

    customers_result = await db.execute(customers_stmt)
    customers = customers_result.scalars().all()

    access_stmt = select(BotAccess.user_id).where(
        BotAccess.bot_id == bot_id
    )

    access_result = await db.execute(access_stmt)
    assigned_user_ids = set(access_result.scalars().all())

    response = []

    for customer in customers:
        response.append({
            "bot_id": bot_id,
            "id": customer.id,
            "name": customer.name,
            "email": getattr(customer, "email", None),
            "already_assigned": customer.id in assigned_user_ids
        })

    return response

async def create_simple_scenario(db: AsyncSession, data):


    if data.form_type not in ["lead", "escalation"]:
        raise ValueError("Invalid form type")


    result = await db.execute(
        select(Admin).where(Admin.id == data.assign_admin_id)
    )
    admin = result.scalar_one_or_none()

    if not admin:
        raise ValueError("Admin not found")


    if admin.organization_id != data.organization_id:
        raise ValueError("Admin does not belong to this organization")

   
    if admin.role_type != "admin":
        raise ValueError("Only admin can be assigned")

    scenario = FormScenario(
        organization_id=data.organization_id,
        form_type=data.form_type,
        name=f"{data.type}",
        condition_field="issue",
        condition_value=data.type,
        assign_admin_id=data.assign_admin_id,
        is_active=True
    )

    db.add(scenario)
    await db.commit()
    await db.refresh(scenario)

    return scenario


async def get_all_scenarios(db):

    query = select(FormScenario).where(
        FormScenario.is_active == True
    ).order_by(FormScenario.priority)

    result = await db.execute(query)

    scenarios = result.scalars().all()

    return scenarios

async def delete_scenario(db: AsyncSession, scenario_id: int):

    result = await db.execute(
        select(FormScenario).where(FormScenario.id == scenario_id)
    )
    scenario = result.scalar_one_or_none()

    if not scenario:
        raise ValueError("Scenario not found")


    await db.delete(scenario)
    await db.commit()

    return True

async def get_available_admins(db, organization_id: int, current_admin_id: int):


    result = await db.execute(
        select(FormScenario.assign_admin_id).where(
            FormScenario.organization_id == organization_id
        )
    )

    used_admin_ids = [
        row[0] for row in result.fetchall() if row[0] is not None
    ]


    exclude_ids = set(used_admin_ids)
    exclude_ids.add(current_admin_id)


    query = select(Admin).where(
        Admin.organization_id == organization_id,  
        Admin.role_type == "admin"                  
    )

    if exclude_ids:
        query = query.where(Admin.id.notin_(exclude_ids))


    result = await db.execute(query)
    admins = result.scalars().all()

    return admins


async def run_assignment_engine(db, background_tasks, form_type: str,admin_id:int):

    result = await db.execute(
        select(FormScenario).where(
            FormScenario.form_type == form_type,
            FormScenario.is_active == True
        )
    )
    scenarios = result.scalars().all()

    assigned_count = 0
    matched_scenarios = set()
    matches = []


    already_used_ids = set()

    if form_type == "lead":
        used_result = await db.execute(
            select(FormScenario.id)
            .join(Lead, FormScenario.assign_admin_id == Lead.form_assigned_admin_id)
            .where(Lead.form_assigned_admin_id != None)
        )
    else:
        used_result = await db.execute(
            select(FormScenario.id)
            .join(CustomerForm, FormScenario.assign_admin_id == CustomerForm.form_assigned_admin_id)
            .where(CustomerForm.form_assigned_admin_id != None)
        )

    already_used_ids = set([row[0] for row in used_result.fetchall()])


    if form_type == "lead":

        lead_result = await db.execute(
            select(Lead).where(Lead.form_assigned_admin_id == None)
        )
        leads = lead_result.scalars().all()


        for lead in leads:
            for s in scenarios:

                condition = (s.condition_value or "").lower().strip()
                title = (lead.title or "").lower().strip()

                if re.search(rf"\b{condition}\b", title):


                    lead.form_assigned_admin_id = s.assign_admin_id

                    vector_id = f"{lead.organization_id}_{admin_id}_{lead.bot_id}_lead_{lead.id}"

                    background_tasks.add_task(
                        delete_vector_from_pinecone,
                        "issue",
                        vector_id,
                        lead.organization_id
                    )

                    admin_result = await db.execute(
                        select(Admin).where(Admin.id == s.assign_admin_id)
                    )
                    admin = admin_result.scalar_one_or_none()

                    if admin:
                        lead.form_assigned_admin = admin.name

                        background_tasks.add_task(
                            send_email,
                            admin.email,
                            "New Lead Assigned",
                            f"Lead: {lead.title}"
                        )

                    lead.form_status = "working"
                    assigned_count += 1

                    matched_scenarios.add(s.id)

                    matches.append({
                        "form_id": lead.id,
                        "scenario_id": s.id,
                        "scenario_type": s.condition_value,
                        "admin_id": s.assign_admin_id
                    })

                    break

            else:
                lead.form_status = "handled_by_ai"


    elif form_type == "escalation":

        form_result = await db.execute(
            select(CustomerForm).where(CustomerForm.form_assigned_admin_id == None)
        )
        forms = form_result.scalars().all()


        for form in forms:
            for s in scenarios:

                condition = (s.condition_value or "").lower().strip()
                title = (form.form_title or "").lower().strip()

            
                if re.search(rf"\b{condition}\b", title):


                    form.form_assigned_admin_id = s.assign_admin_id
                    vector_id = f"{form.organization_id}_{admin_id}_{form.bot_id}_escalation_{form.id}"

                    background_tasks.add_task(
                        delete_vector_from_pinecone,
                        "issue",
                        vector_id,
                        form.organization_id
                    )

                    admin_result = await db.execute(
                        select(Admin).where(Admin.id == s.assign_admin_id)
                    )
                    admin = admin_result.scalar_one_or_none()

                    if admin:
                        form.form_assigned_admin = admin.name

                        background_tasks.add_task(
                            send_email,
                            admin.email,
                            "New Escalation Assigned",
                            f"Form: {form.form_title}"
                        )

                    form.form_status = "working"
                    assigned_count += 1

                    matched_scenarios.add(s.id)

                    matches.append({
                        "form_id": form.id,
                        "scenario_id": s.id,
                        "scenario_type": s.condition_value,
                        "admin_id": s.assign_admin_id
                    })

                    break

            else:
                form.form_status = "handled_by_ai"


    await db.commit()


    used_now = matched_scenarios
    already_used = already_used_ids - matched_scenarios

    unused = [
        s for s in scenarios
        if s.id not in used_now and s.id not in already_used_ids
    ]


    return {
        "assigned_count": assigned_count,
        "matches": matches,

        "already_used_scenarios": [
            {
                "scenario_id": s.id,
                "type": s.condition_value
            }
            for s in scenarios
            if s.id in already_used
        ],

        "unused_scenarios": [
            {
                "scenario_id": s.id,
                "type": s.condition_value
            }
            for s in unused
        ]
    }


async def get_scenario_status(db: AsyncSession, form_type: str):

    result = await db.execute(
        select(FormScenario).where(
            FormScenario.form_type == form_type,
            FormScenario.is_active == True
        )
    )
    scenarios = result.scalars().all()

    matches = []
    matched_scenarios = set()

    if form_type == "lead":

        result = await db.execute(
            select(Lead).where(Lead.form_assigned_admin_id != None)
        )
        forms = result.scalars().all()

    else:
        result = await db.execute(
            select(CustomerForm).where(CustomerForm.form_assigned_admin_id != None)
        )
        forms = result.scalars().all()


    for form in forms:
        for s in scenarios:
            if s.assign_admin_id == form.form_assigned_admin_id:

                matched_scenarios.add(s.id)

                matches.append({
                    "form_id": form.id,
                    "scenario_id": s.id,
                    "scenario_type": s.condition_value,
                    "admin_id": s.assign_admin_id
                })


    already_used = matched_scenarios

    unused = [
        s for s in scenarios
        if s.id not in already_used
    ]

    return {
        "matches": matches,

        "already_used_scenarios": [
            {
                "scenario_id": s.id,
                "type": s.condition_value
            }
            for s in scenarios
            if s.id in already_used
        ],

        "unused_scenarios": [
            {
                "scenario_id": s.id,
                "type": s.condition_value
            }
            for s in unused
        ]
    }