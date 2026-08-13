from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.dialects.postgresql import insert
from app.core.email_utils import build_html_email, send_email
from app.models.admin_model import Admin
from app.models.bot_model import Bot, BotAccess
from app.models.customer_model import Customer
from app.schemas.bot_schema import BotCreate, ConnectTriggerRequest, ScenarioCreate, UpdateBotModelRequest
from app.services.bot_services import create_bot, create_simple_scenario, delete_bot_service, delete_scenario, delete_workflow_data, get_admins_with_access_status, get_all_scenarios, get_available_admins, get_bots, get_customers_with_access_status, get_prompt, get_scenario_status, handle_workflow_trigger, process_structured_upload, run_assignment_engine, update_bot_model_service
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db
from app.core.role_guards import admin_only, org_admin_both
from sqlalchemy.future import select
from sqlalchemy import delete
bot_router = APIRouter(prefix="/bot", tags=["Bot"])


@bot_router.post("/bot_create")
async def create_bot_api(bot: BotCreate,admin_payload: dict = Depends(admin_only),  db: AsyncSession = Depends(get_db)):
    admin_id = admin_payload["user_id"]
    return await create_bot(db, bot,admin_id)
     

@bot_router.get("/bot_list")
async def list_bots_api(
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    admin_id = admin_payload["user_id"]
    org_id = admin_payload["company_id"]
    role = 3

    return await get_bots(db, admin_id, org_id, role)


@bot_router.get("/bot/{bot_id}")
async def get_bot_detail_api(
    bot_id: int,
    admin_payload: dict = Depends(admin_only),  
    db: AsyncSession = Depends(get_db)
):
    user_id = admin_payload["user_id"]  
    role = admin_payload["role"]


    result = await db.execute(
        select(Bot).where(Bot.id == bot_id)
    )
    bot = result.scalar_one_or_none()

    if not bot:
        raise HTTPException(status_code=404, detail="Bot not found")

    if bot.admin_id == user_id:
        assigned_by = "self"

    else:
        access_result = await db.execute(
            select(Admin.name)
            .join(BotAccess, Admin.id == BotAccess.assigned_by)
            .where(
                BotAccess.bot_id == bot_id,
                BotAccess.user_id == user_id,
                BotAccess.role == role
            )
        )

        assigned_by_name = access_result.scalar()
        assigned_by = assigned_by_name if assigned_by_name else "unknown"

    return {
        "id": bot.id,
        "org_id": bot.org_id,
        "name": bot.name,
        "type": bot.type,
        "status": bot.status,
        "model_name": bot.model_name,
        "visibility": bot.visibility,
        "created_at": bot.created_at,
        "assigned_by": assigned_by   
    }


@bot_router.post("/bot-upload", dependencies=[Depends(org_admin_both)])
async def bot_file_upload(
    background_tasks: BackgroundTasks,
    bot_id: int = Form(...),
    file: UploadFile = File(...),
    auth=Depends(org_admin_both),
    db: AsyncSession = Depends(get_db)
):
    org_id = auth["company_id"]

    bot_query = await db.execute(
        select(Bot).where(Bot.id == bot_id, Bot.org_id == org_id)
    )
    bot = bot_query.scalar_one_or_none()

    bot_type = bot.type 

    if not bot:
        raise HTTPException(403, "Bot not found or unauthorized")

    file_bytes = await file.read()
    filename = file.filename.lower()

    if filename.endswith((".json", ".csv", ".xlsx", ".xls")):
        result = await process_structured_upload(
            file_bytes=file_bytes,
            filename=filename,
            org_id=org_id,
            bot_id=bot_id,
            bot_type=bot_type,
            background_tasks=background_tasks
        )
    else:
        raise HTTPException(400, "Unsupported file type")

    return result



@bot_router.post("/connect-trigger")
async def connect_trigger(req: ConnectTriggerRequest ,background_tasks: BackgroundTasks,db: AsyncSession = Depends(get_db)):
    return await handle_workflow_trigger(req,background_tasks, db)

@bot_router.post("/disconnect-trigger")
async def disconnect_workflow(req: ConnectTriggerRequest,db: AsyncSession = Depends(get_db)):
   
    return await delete_workflow_data(req,db)

@bot_router.post("/update-prompt")
async def update_prompt(bot_id: int, prompt: str, db: AsyncSession= Depends(get_db)):

    result = await db.execute(
        select(Bot).where(Bot.id == bot_id)
    )

    bot = result.scalars().first()

    if not bot:
        return {"error": "Bot not found"}

    bot.system_prompt = prompt
    await db.commit()

    return {"message": "Prompt updated"}

@bot_router.get("/get-prompt")
async def get_bot_prompt(bot_id:int, db:AsyncSession= Depends(get_db)):

    return await get_prompt(db , bot_id)

@bot_router.put("/bot/update-model")
async def update_bot_model(req: UpdateBotModelRequest,db: AsyncSession = Depends(get_db)):
    return await update_bot_model_service(req, db)



@bot_router.post("/assign-access")
async def assign_access(
    bot_id: int,
    user_ids: list[int],
    role: int,
    background_tasks: BackgroundTasks,
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    admin_id = admin_payload["user_id"]
    org_id = admin_payload["company_id"]

    chatbot_link = f"https://xperiential.io/external-chatbot?bot_id={bot_id}&org_id={org_id}"

    values = [
        {
            "bot_id": bot_id,
            "user_id": user_id,
            "role": role,
            "assigned_by": admin_id
        }
        for user_id in user_ids
    ]

    stmt = insert(BotAccess).values(values)
    stmt = stmt.on_conflict_do_nothing(
        index_elements=["bot_id", "user_id", "role"]
    )

    await db.execute(stmt)
    await db.commit()

    customers_stmt = select(Customer).where(Customer.id.in_(user_ids))
    result = await db.execute(customers_stmt)
    customers = result.scalars().all()


    for customer in customers:
        if not customer.email:
            continue
        html_body = build_html_email(
            title="Chatbot Access Granted",
            subtitle="You have been granted access to a chatbot. Click below to start using it.",
            sections=[
                ("Email", customer.email),
                ("Role", "AI Agent User"),

            ],
            cta_url=chatbot_link,
            cta_text="Open Chatbot"
        )

        background_tasks.add_task(
            send_email,
            customer.email,
            "Chatbot Access",
            "You have been granted access to a chatbot.",
            html_body
        )

    return {"message": "Access assigned (duplicates ignored)"}


@bot_router.post("/remove-access")
async def remove_access(
    bot_id: int,
    user_ids: list[int],
    role: int,
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    admin_id = admin_payload["user_id"]

    stmt = delete(BotAccess).where(
        BotAccess.bot_id == bot_id,
        BotAccess.user_id.in_(user_ids),
        BotAccess.role == role
    )

    await db.execute(stmt)
    await db.commit()

    return {"message": "Access removed successfully"}

@bot_router.delete("/delete-bot/{bot_id}")
async def delete_bot_api(
    bot_id: int,
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    admin_id = admin_payload["user_id"]

    return await delete_bot_service(db, bot_id, admin_id)


@bot_router.get("/admins-for-assignment/{bot_id}")
async def get_admins_for_assignment(
    bot_id: int,
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    admin_id = admin_payload["user_id"]
    org_id = admin_payload["company_id"]

    return await get_admins_with_access_status(
        db,
        bot_id,
        admin_id,
        org_id
    )

@bot_router.get("/customers-for-assignment/{bot_id}")
async def get_customers_for_assignment(
    bot_id: int,
    admin_payload: dict = Depends(admin_only),
    db: AsyncSession = Depends(get_db)
):
    org_id = admin_payload["company_id"]

    return await get_customers_with_access_status(
        db,
        bot_id,
        org_id
    )


@bot_router.post("/scenario/create")
async def create_scenario_api(
    data: ScenarioCreate,
    db: AsyncSession = Depends(get_db)   
):
    try:
        scenario = await create_simple_scenario(db, data)  

        return {
            "message": "Scenario created successfully",
            "scenario_id": scenario.id
        }

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))



@bot_router.get("/scenarios")
async def get_all_scenarios_api(
    db: AsyncSession = Depends(get_db)
):
    try:
        scenarios = await get_all_scenarios(db)

        return {
            "count": len(scenarios),
            "data": [
                {
                    "id": s.id,
                    "org_id":s.organization_id,
                    "name": s.name,
                    "form_type": s.form_type,
                    "condition_field": s.condition_field,
                    "condition_value": s.condition_value,
                    "assign_admin_id": s.assign_admin_id,
                }
                for s in scenarios
            ]
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@bot_router.delete("/scenario/{scenario_id}")
async def delete_scenario_api(
    scenario_id: int,
    db: AsyncSession = Depends(get_db)
):
    try:
        await delete_scenario(db, scenario_id)

        return {
            "message": "Scenario permanently deleted"
        }

    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))



@bot_router.get("/available-admins/{org_id}")
async def get_available_admins_api(
    org_id: int,
    db: AsyncSession = Depends(get_db),
    current_admin=Depends(admin_only)   
):
    
    admin_id = current_admin["user_id"]
 
    try:
        admins = await get_available_admins(
            db,
            org_id,
            admin_id  
        )

        return {
            "count": len(admins),
            "data": [
                {
                    "id": a.id,
                    "name": a.name,
                    "email": a.email
                }
                for a in admins
            ]
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    

@bot_router.post("/run-assignment/{form_type}")
async def run_assignment_api(
    form_type: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    auth = Depends(admin_only)
):  
    admin_id = auth["user_id"]
    try:
        if form_type not in ["lead", "escalation"]:
            raise HTTPException(status_code=400, detail="Invalid form type")
        count = await run_assignment_engine(db, background_tasks, form_type,admin_id)

        return {
            "message": f"{form_type} assignment completed",
            "assigned_count": count
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    

@bot_router.get("/scenario/status/{form_type}")
async def get_scenario_status_api(
    form_type: str,
    db: AsyncSession = Depends(get_db)
):
    try:
        data = await get_scenario_status(db, form_type)

        return {
            "message": "Scenario status fetched",
            "data": data
        }

    except Exception as e:
      
        raise HTTPException(status_code=500, detail=str(e))