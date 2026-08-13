

from app.services.bot_services import get_prompt

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, UploadFile
from app.services.admin_services import get_customer_detail_for_admin
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.connection import get_db

from app.schemas.chatbot_customer_schema import (
    CustomerVerifySchema,
    ChatRequestSchema,
    EndChatRequest,
    EscalationFormSchema,
    LeadCreateSchema,
    RoleBasedChatRequestSchema,
    SaveChatHistoryRequest
)
import asyncio
import json

from app.services.chatbot_customer_services import (
    auto_verify_customer_service,
    create_lead_from_form_service,
    delete_session_data,
    generate_and_save_summary_on_chat_end,
    create_lead_from_form_service,
    get_last_session_chats,
    process_file_upload,
    save_customer_chat_history,
    verify_customer_service,
    create_escalation_form_service,
    get_summary_by_form_service
)

from app.services.chatbot_services import build_context_nonverified, build_previous_conversation, detect_query_type, detect_query_type_nonverified, generate_embedding, search_pinecone,search_pinecone_issue, search_pinecone_nonverified, search_pinecone_session,transcribe_audio
from pinecone import Pinecone
from openai import OpenAI
from app.core.config import settings
import anthropic 
from google import genai


pc = Pinecone(api_key=settings.PINECONE_API_KEY)
client_gemini = genai.Client(api_key=settings.GEMINI_API_KEY)
client = OpenAI(api_key=settings.OPENAI_API_KEY)
claude_client = anthropic.Anthropic(api_key=settings.CLAUDE_API_KEY)

ISSUE_INDEX = "issue"
CUSTOMER_INDEX = "customers"

router = APIRouter(prefix="/chatbot", tags=["Customer Chatbot"])


#  STEP 1 — VERIFY CUSTOMER
@router.post("/verify-customer")
async def verify_customer(payload: CustomerVerifySchema, db: AsyncSession = Depends(get_db)):
    return await verify_customer_service(db, payload)


@router.get("/auto-verify")
async def auto_verify_customer(
    request: Request,
    org_id: int = Query(...),
    db: AsyncSession = Depends(get_db),
):
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return {"verified": False}

    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        return {"verified": False}

    return await auto_verify_customer_service(db, token, org_id)

@router.post("/speech-to-text")
async def speech_to_text(
    audio: UploadFile = File(...),
):
    text = await transcribe_audio(audio)
    return {"text": text}


@router.post("/ask-question-nonverified")
async def ask_question_nonverified(payload: dict):
    question = payload.get("question")
    last_messages = payload.get("last_messages", [])
    if not question:
        return {"error": "Question is required"}
    query_type = detect_query_type_nonverified(question)

    namespace_map = {
        "building_unit": "building_unit",
        "unit_amenity": "unit_amenities",
        "building_amenity": "building_amenities"
    }
    if query_type not in namespace_map:
        return {
            "answer": "Please ask questions related to units or amenities.",
            "escalation_required": False
        }
    namespace = namespace_map[query_type]

    results = await asyncio.to_thread(search_pinecone_nonverified,question,namespace,query_type)

    context = build_context_nonverified(results.matches)
    if not context:
        return {
            "answer": "Your request has been forwarded to our support team.",
            "escalation_required": True
        }
    
    previous_conversation = build_previous_conversation(last_messages)

    prompt = f"""
You are a professional real estate chatbot.

Your job is to answer questions ONLY using the provided CONTEXT.
You have access to previous conversation to understand the topic.

STRICT RULES:
- NEVER use information outside CONTEXT
- NEVER hallucinate
- Keep answers short and clear
- If data is missing, escalate politely
- Understand follow-up questions using conversation history

CONVERSATION UNDERSTANDING RULES:
- Identify the CURRENT ACTIVE TOPIC from previous conversation:
  • RENT → only rental units (monthly rent)
  • SALE → only sale units (sale price)
  • AMENITIES → only amenities data
- Once a topic is active, DO NOT mix other data types
- If user previously asked about RENT, ignore SALE units completely
- If user previously asked about SALE, ignore RENT units completely

FOLLOW-UP QUESTION RULES:
- If user asks vague questions like:
  "give me name", "which one", "details", "tell me"
  → infer meaning from active topic
- "name" ALWAYS means unit identifier (e.g., Unit 1A)
- Prefer AVAILABLE units unless user explicitly asks otherwise

ESCALATION RULE:
- If the answer is truly not present in CONTEXT, reply:
  "I don’t have that information in the current data."

PREVIOUS CONVERSATION (for understanding only):
{previous_conversation}

CONTEXT:
{context}

USER QUESTION:
{question}

FINAL ANSWER:
"""

    completion = await asyncio.to_thread(
        client.chat.completions.create,
        model=settings.OPENAI_MODEL,
        messages=[
            {"role": "system", "content": "You are a helpful real estate assistant."},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )
    answer = completion.choices[0].message.content.strip()
    return {
        "answer": answer,
        "escalation_required": False
    }


@router.post("/ask-question")
async def ask_question(payload: ChatRequestSchema,request: Request,db: AsyncSession = Depends(get_db)):

    customer_id = payload.customer_id
    org_id = payload.org_id
    role = payload.role.lower()
    question = payload.question
    bot_id = 0


    context_chunks = []
    last_session_data = await get_last_session_chats(
        db=db,
        customer_id=customer_id
    )
    history_context = ""
    chats = []

    no_info_patterns = [
        "i don't have",
        "i do not have",
        "i couldn",
        "not available in the provided context",
        "not available in the context",
        "no information about",
        "information not available",
        "please provide more details",
        "clarify your question"
    ]

    def is_low_confidence_bot_reply(text: str) -> bool:
        normalized = (text or "").strip().lower()
        if not normalized:
            return True
        return any(pattern in normalized for pattern in no_info_patterns)

    if last_session_data and last_session_data.get("chats"):
        chats = last_session_data["chats"][-6:]
        for chat in chats:
            user_text = str(chat.get("user", "")).strip()
            bot_text = str(chat.get("bot", "")).strip()

            if not user_text and not bot_text:
                continue

            if is_low_confidence_bot_reply(bot_text):
                history_context += f"""
    User: {user_text}
    """
                continue

            history_context += f"""
    User: {user_text}
    Bot: {bot_text}
    """
    query_type = detect_query_type(
    question=question,
    history_context=history_context
)


    def extract_context_text(match) -> str:
        metadata = getattr(match, "metadata", {}) or {}

        direct_text = (
            metadata.get("content")
            or metadata.get("chunk_text")
            or metadata.get("stored_text")
            or metadata.get("text")
            or ""
        )
        if direct_text:
            return str(direct_text)

        first_name = (metadata.get("first_name") or "").strip()
        last_name = (metadata.get("last_name") or "").strip()
        full_name = f"{first_name} {last_name}".strip()

        profile_fields = [
            f"Full Name: {full_name}" if full_name else "",
            f"First Name: {first_name}" if first_name else "",
            f"Last Name: {last_name}" if last_name else "",
            f"Email: {metadata.get('email')}" if metadata.get("email") else "",
            f"Phone: {metadata.get('phone')}" if metadata.get("phone") else "",
            f"Account Status: {metadata.get('account_status')}" if metadata.get("account_status") else "",
            f"Service Name: {metadata.get('service_name')}" if metadata.get("service_name") else "",
            f"Billing Cycle: {metadata.get('billing_cycle')}" if metadata.get("billing_cycle") else "",
            f"Price: {metadata.get('price')}" if metadata.get("price") else "",
            f"City: {metadata.get('city')}" if metadata.get("location") else "",
        ]
        profile_text = "\n".join([line for line in profile_fields if line])
        if profile_text:
            return profile_text

        return json.dumps(metadata)

    def append_matches_to_context(matches):
        for match in matches:
            extracted = extract_context_text(match)
            if extracted:
                context_chunks.append(extracted)

    if query_type == "customer_data":

        results = await asyncio.to_thread(
            search_pinecone,
            customer_id,
            question,
            org_id,
            role
        )
        append_matches_to_context(results.matches)
    
    elif query_type == "issue_data":

        results = await asyncio.to_thread(
            search_pinecone_issue,
            org_id,
            question,
            bot_id,
            role
        )

        append_matches_to_context(results.matches)

    else:

        issue_results, cust_results = await asyncio.gather(
            asyncio.to_thread(search_pinecone_issue, org_id, question, bot_id,role),
            asyncio.to_thread(search_pinecone, customer_id, question, org_id, role)
        )

        append_matches_to_context(issue_results.matches)
        append_matches_to_context(cust_results.matches)


    if not context_chunks:
        issue_results, cust_results = await asyncio.gather(
            asyncio.to_thread(search_pinecone_issue, org_id, question,bot_id, role),
            asyncio.to_thread(search_pinecone, customer_id, question, org_id, role)
        )

        append_matches_to_context(issue_results.matches)
        append_matches_to_context(cust_results.matches)


    prompt = f"""
You are a customer support assistant for a verified customer.

Your job is to answer using CURRENT CONTEXT first, and Previous conversation only as support.
The user is already verified. If the user's own profile/service/billing details are present in CONTEXT, you SHOULD provide them clearly.

Previous conversation:
{history_context}

Rules:
1. Priority order is strict:
   - First: CURRENT CONTEXT (highest priority)
   - Second: Previous conversation only for follow-up intent/reference
   - Never let old answers override current CONTEXT.
2. Reply in the same language as user question.
2a. LANGUAGE PRIORITY (MANDATORY):
   - Detect language from QUESTION only.
   - Final answer MUST be in QUESTION language.
   - Do NOT switch language because history/context is in another language.
3. If user asks personal details (name, full name, location, city, address, country, plan, service, bill amount, status), return them when present in CONTEXT.
4. Treat these as equivalent when answering:
   - location -> city/address/country
   - full name -> first_name + last_name (or Full Name if present)
   - service bill amount -> price/amount/billing fields
5. Issue-resolution handling (VERY IMPORTANT):
   - If user asks for step/resolution/process of an issue, find the row where "Issue" matches user issue text (case-insensitive, closest match in CONTEXT order).
   - Return answer from "Resolution_Steps" of that matched row.
   - If row also has Router_Call / Suggestion_Time / Priority, include them briefly only if user asks for more details.
   - Do not answer from a different issue if exact issue exists in CONTEXT.
6. If user asks about previous chat (example: "my last question", "previous answer"), use Previous conversation to answer.
7. IMPORTANT stale-history rule:
   - Ignore old assistant fallback lines like "I don't have information", "not available", etc. when CURRENT CONTEXT now contains relevant data.
   - If CURRENT CONTEXT has answer, always answer from CURRENT CONTEXT even if previous conversation had no-answer message.
8. If the user sends only a greeting (hi/hello/hey), respond warmly and ask how you can help.
9. For follow-up questions, infer topic from Previous conversation.
10. Keep answer short, clear, and human. Use natural support tone (friendly + professional), not robotic template lines.
11. Never ask for DOB, phone verification, or unrelated account checks.
12. Do not refuse personal details if they are already present in CONTEXT for this verified user.
13. For issue step queries, respond in this practical support style:
    - Start with: "These are the steps for your issue:"
    - Then provide the matched step clearly.
    - Keep tone human and helpful.
    Example:
    "These are the steps for your issue: Please share standard, holiday, and special hours."
14. If user asks only one item, give concise step-focused answer (1-2 lines), unless user asks for full details.
15. If question is unrelated to previous question, ignore Previous conversation and answer only from CURRENT CONTEXT.
16. CONTEXT PRIORITY (CRITICAL):
    Always answer from CURRENT CONTEXT.
    Re-check CONTEXT every time, even for repeated questions.
    Never rely on memory or past answers.

17. HISTORY USAGE:
    Use Previous conversation only for intent, not for facts.
    If CURRENT CONTEXT has no relevant data, then use history as fallback.

18. DYNAMIC DATA RULE:
    User data can change anytime.
    Always treat CURRENT CONTEXT as the latest and correct source.
    Ignore outdated values from history.

19. NO MEMORY REUSE:
    Do not reuse previously generated answers.
    Always generate fresh answers from CURRENT CONTEXT.

20. CONTEXT OVERRIDE:
    If CURRENT CONTEXT has a value, it always overrides history without exception.

21. DATASET:
    "_dataset_category" = dataset name.


CONTEXT:
{context_chunks}

QUESTION:
{question}

FINAL ANSWER:
"""
    completion = await asyncio.to_thread(
        client.chat.completions.create,
        model=settings.OPENAI_MODEL,
        messages=[
            {"role": "system", "content": "Helpful assistant"},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )

    answer = completion.choices[0].message.content.strip()

    return {
        "answer": answer,
        "escalation_required": False
    }


@router.post("/escalation-form")
async def create_escalation_form(
    payload: EscalationFormSchema,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db)
):
    return await create_escalation_form_service(
        db=db,
        payload=payload,
        background_tasks=background_tasks
    )


@router.post("/end-chat-summary")
async def end_chat_and_generate_summary(
    payload: EndChatRequest,
    db: AsyncSession = Depends(get_db)
):

    await generate_and_save_summary_on_chat_end(
        db=db,
        customer_id=payload.customer_id,
        form_id=payload.form_id,
        conversation_text=payload.conversation_text
    )

    return {
        "message": "Chat ended and AI summary saved successfully"
    }

@router.post("/save-chat-history")
async def save_chat_history(
    payload: SaveChatHistoryRequest,
    db: AsyncSession = Depends(get_db)
):

    data = await save_customer_chat_history(
        db=db,
        customer_id=payload.customer_id,
        user_message=payload.user_message,
        bot_response=payload.bot_response,
        new_session=payload.new_session
    )

    return {
        "message": "Chat history saved",
        "data": data
    }

@router.get("/last-session-chats/{customer_id}")
async def last_session_chats(customer_id: int,db: AsyncSession = Depends(get_db)):
    data = await get_last_session_chats(db=db,customer_id=customer_id)
    return {
        "message": "Last session chats fetched",
        "data": data
    }

@router.get("/ai_agent_summary/{form_id}")
async def get_summary_by_form(form_id: int, db: AsyncSession = Depends(get_db)):
    return await get_summary_by_form_service(db, form_id)

@router.get("/customer_detail/{customer_id}")
async def customer_detail_cuatbot(customer_id: int, db: AsyncSession = Depends(get_db)):
    return await get_customer_detail_for_admin(db, customer_id)


@router.post("/leads/submit-form")
async def submit_lead_form(
    payload: LeadCreateSchema,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db)
):
    return await create_lead_from_form_service(
        db=db,
        payload=payload,
        background_tasks=background_tasks
    )


@router.post("/admin/ask-question")
async def admin_ask_question(payload: RoleBasedChatRequestSchema, db:AsyncSession= Depends(get_db)):

    org_id = payload.org_id
    question = payload.question
    dataset_name = payload.dataset_name
    model_provider = payload.model
    bot_id = payload.bot_id 
    session_id = payload.session_id 


    user_prompt = await get_prompt(db, bot_id)

    context_chunks = []
  
    main_results = await asyncio.to_thread(
        search_pinecone_issue,
        org_id,
        question,
        bot_id,
        "admin",
        dataset_name
    )

    file_results = None

    if session_id:
        namespace = f"{org_id}_session_{session_id}"

        file_results = await asyncio.to_thread(
            search_pinecone_session,  
            namespace,
            question
        )

    all_matches = []

    if main_results:
        all_matches.extend(main_results.matches)

    if file_results:
        all_matches.extend(file_results.matches)

    def extract_admin_context_text(match) -> str:
        metadata = getattr(match, "metadata", {}) or {}
        direct_text = (
            metadata.get("text")
            or metadata.get("content")
            or metadata.get("stored_text")
            or metadata.get("chunk_text")
            or ""
        )
        if direct_text:
            return str(direct_text)
        return json.dumps(metadata)

    for match in all_matches:
        extracted = extract_admin_context_text(match)
        if extracted:
            context_chunks.append(extracted)

    context = context_chunks if context_chunks else ["NO_CONTEXT_AVAILABLE"]

    prompt = f"""
    {user_prompt}

    =====================
    CONTEXT
    =====================
    {context}

    =====================
    QUESTION
    =====================
    {question}

    =====================
    ANSWER
    =====================
    """
    answer = await generate_response(model_provider, prompt)
    return {
        "answer": answer,
        "escalation_required": False
    }

async def generate_response(provider: str, prompt: str):

    
    try:
        if provider == "openai":
            completion = await asyncio.to_thread(
                client.chat.completions.create,
                model=settings.OPENAI_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "Context-grounded internal assistant. No personal-data prompts. No assumptions."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0
            )
            return completion.choices[0].message.content.strip()

        elif provider == "claude":
            response = await asyncio.to_thread(
                claude_client.messages.create,
                model=settings.CLAUDE_MODEL,
                max_tokens=1000,
                temperature=0,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )

            return response.content[0].text.strip()

        elif provider == "gemini":

            response = await asyncio.to_thread(
                client_gemini.models.generate_content,
                model=settings.GEMINI_MODEL,
                contents=prompt
            )
            return response.text.strip()

        else:
            raise ValueError("Invalid model provider")
        
    except Exception as e:
        raise RuntimeError(f"{provider} failed: {str(e)}")

#

@router.post("/chat/upload-file")
async def upload_file(file: UploadFile, org_id: int):

    content = await file.read()

    session_id = await process_file_upload(content,file.filename, org_id)

    return {
        "message": "File uploaded successfully",
        "session_id": session_id
    }


# ---------------- CLEAR SESSION ----------------
@router.delete("/chat/clear-session")
async def clear_session(org_id: int, session_id: str):

    await delete_session_data(org_id, session_id)

    return {
        "message": "Session cleared"
    }