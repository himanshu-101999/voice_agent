import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pinecone import Pinecone
from openai import OpenAI
from app.core.config import settings

ISSUE_INDEX = "issue"
CUSTOMER_INDEX = "customers"
NON_INDEX = "nonverified"

EMBEDDING_MODEL = "text-embedding-3-large"

pc = Pinecone(api_key=settings.PINECONE_API_KEY)
client = OpenAI(api_key=settings.OPENAI_API_KEY)


async def transcribe_audio(audio) -> str:
    audio_bytes = await audio.read()

    transcript = client.audio.transcriptions.create(
        file=(audio.filename, audio_bytes),  
        model="whisper-1",
    )
    return transcript.text


def create_index():
    if not pc.has_index(CUSTOMER_INDEX):
        pc.create_index(
            name=CUSTOMER_INDEX,
            dimension=3072,  
            metric="cosine",
            spec={
                "serverless": {
                    "cloud": "aws",
                    "region": "us-east-1"
                }
            }
        )


def upload_records_customer(user_id: str, records,org_id: str):
    create_index()
    index = pc.Index(CUSTOMER_INDEX)

    vectors = []

    for record in records:
        text = record["chunk_text"]

        embedding = generate_embedding(text)

        vectors.append({
            "id": record.get("id") or record["_id"],
            "values": embedding,
            "metadata": {
                "chunk_text": text,
                "customer_id": user_id,
                "org_id": str(org_id),
                "type": "customer_detail" 
      

            }
        })

    index.upsert(
        vectors=vectors,
        namespace=user_id
    )


def upload_records_service(user_id: str, records,org_id: str,customer_service_id: str):
    create_index()
    index = pc.Index(CUSTOMER_INDEX)

    vectors = []

    for record in records:
        text = record["chunk_text"]

        embedding = generate_embedding(text)

        vectors.append({
            "id": record.get("id") or record["_id"],
            "values": embedding,
            "metadata": {
                "chunk_text": text,
                "customer_id": user_id,
                "org_id": str(org_id),
                "customer_service_id": customer_service_id,
                "type": "customer_service"
      

            }
        })

    index.upsert(
        vectors=vectors,
        namespace=user_id
    )

    
def chunk_text(text: str, chunk_size: int = 1000):
    return [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]

def generate_embedding(text: str):
    response = client.embeddings.create(
        model=EMBEDDING_MODEL,
        input=text
    )
    return response.data[0].embedding



def detect_query_type(question: str, history_context: str = ""):
    """
    Decide which data should answer the query:
    issue_data or customer_data
    """

    prompt = f"""
You are a strict classification system for a customer support platform.

Classify the query into EXACTLY ONE:
- issue_data
- customer_data

RULES:
1. Personal queries (my, me, account, billing, profile, name, email) → customer_data
2. Plans, services, issues, pricing, troubleshooting → issue_data

CONTEXT RULE (CRITICAL):
- If the current question is incomplete or ambiguous,
  use Previous Conversation to understand intent.
- Follow-up questions MUST inherit previous intent.

Examples:

Previous: "What is my name?"
Current: "What is name?"
Answer: customer_data

Previous: "Show my billing"
Current: "And last month?"
Answer: customer_data

Previous: "What is premium plan?"
Current: "Price?"
Answer: issue_data

Previous Conversation:
{history_context}

Current Question:
{question}

Answer (ONLY one word):
"""

    response = client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        messages=[
            {"role": "system", "content": "Strict classifier. Return only one word."},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )

    return response.choices[0].message.content.strip().lower()

def detect_query_type_nonverified(question: str):
    """
    Decide which Pinecone data should answer the query:
    building_unit, building_amenity, or unit_amenity
    """

    prompt = f"""
    You are a strict classification system for a real estate support chatbot.

    Your task is to classify the user question into EXACTLY ONE category.

    Categories:
    - building_unit → unit details such as rent, sale price, size, bedrooms, floor, availability, unit number
    - building_amenity → amenities that belong to the building like parking, elevator, security, swimming pool, power backup
    - unit_amenity → amenities that belong to an individual unit like balcony, furnished, air conditioning, renovation type
    Rules (VERY IMPORTANT):
    - Reply with ONLY one word
    - Do NOT explain your decision
    - Do NOT add punctuation
    - Do NOT add extra text
    - Output must be exactly one of:
      building_unit
      building_amenity
      unit_amenity

    Examples:

    User: "What is the rent of unit 1A?"
    Answer: building_unit

    User: "How many bedrooms does unit 3C have?"
    Answer: building_unit

    User: "Is unit 5E available?"
    Answer: building_unit

    User: "Does the building have parking?"
    Answer: building_amenity

    User: "Is there a swimming pool in the building?"
    Answer: building_amenity

    User: "Does the building have an elevator?"
    Answer: building_amenity

    User: "Is the unit furnished?"
    Answer: unit_amenity

    User: "Does this unit have a balcony?"
    Answer: unit_amenity

    User: "Is air conditioning available in the unit?"
    Answer: unit_amenity

    User Question:
    {question}

    Answer:
    """
    response = client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        messages=[
            {"role": "system", "content": "Strictly classify real estate query type."},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )
    return response.choices[0].message.content.strip().lower()


def build_previous_conversation(messages):
    lines = []
    for m in messages:
        role = "User" if m["role"] == "user" else "Assistant"
        lines.append(f"{role}: {m['content']}")
    return "\n".join(lines)


def get_index_name(query_type: str):
    if query_type == "issue_data":
        return ISSUE_INDEX
    else:
        return CUSTOMER_INDEX
def build_context_nonverified(matches):
    context = []
    for m in matches:
        text = m.metadata.get("text")
        if text:
            context.append(text)
    return "\n".join(context)

def search_pinecone_nonverified(question: str, namespace: str, record_type: str):
    index = pc.Index(NON_INDEX)
    embedding = generate_embedding(question)

    return index.query(
        vector=embedding,
        namespace=namespace,
        filter={"type": record_type},
        top_k=5,
        include_metadata=True
    )


def search_pinecone(user_id: str, query: str, org_id: str, role: str):
    index = pc.Index(CUSTOMER_INDEX)

    query_embedding = generate_embedding(query)

    return index.query(
        namespace=str(user_id),
        vector=query_embedding,
        top_k=5,
        include_metadata=True
    )



def search_pinecone_issue(org_id: str, query: str,bot_id:str, role: str, dataset_name: list = None):
    index = pc.Index(ISSUE_INDEX)


    query_embedding = generate_embedding(query)

    filter_dict = {
        "type": role,
        "bot_id": str(bot_id) 
    }

    cleaned_dataset = [d.lower() for d in dataset_name if d and d.strip()] if dataset_name else []

    if role == "admin" and cleaned_dataset:
        filter_dict["dataset_category"] = {
            "$in": cleaned_dataset
        }
    else:
        print("Admin → No dataset filter → fetching ALL data")


    result = index.query(
        namespace=str(org_id),
        vector=query_embedding,
        top_k=50,
        include_metadata=True,
        filter=filter_dict
    )

    return result

def search_pinecone_session(namespace: str, query: str):

    index = pc.Index("issue")

    query_embedding = generate_embedding(query)

    result = index.query(
        namespace=namespace,
        vector=query_embedding,
        top_k=5,
        include_metadata=True
    )

    return result

def delete_customer_vectors_sync(customer_id: str):
    try:
        index = pc.Index(CUSTOMER_INDEX)
        index.delete(
            delete_all=True,
            namespace=str(customer_id)
        )
    except Exception as e:
        if "not found" in str(e).lower() or "404" in str(e):
            print(f"Namespace for customer {customer_id} not found (already deleted or never created)")
        else:
            raise


async def delete_customer_vectors(customer_id: str):
    await asyncio.to_thread(
        delete_customer_vectors_sync,
        customer_id
    )
