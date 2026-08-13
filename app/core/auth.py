from openai import AsyncOpenAI
from app.core.config import settings

client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)


async def detect_issue_type(title: str = "", description: str = "") -> str:
    prompt = f"""
You are an AI assistant responsible for classifying customer issues into the most appropriate category.

Primary Categories:
["rent", "finance", "sales", "membership"]

Extended Rule:
- If the issue clearly belongs to a domain outside the primary categories (e.g., gym, hospital, school, legal, technical, etc.), create and return a SHORT, relevant category name (one or two words max).
- Do NOT force classification into the primary categories if it doesn't fit.

Instructions:
- Analyze both Title and Description carefully.
- Identify the main intent and context.
- Use these guidelines:
  - "rent" → room, flat, tenant, landlord, lease, rent, maintenance
  - "finance" → payments, refunds, billing, invoices, transactions
  - "sales" → product inquiries, pricing, availability, offers, buying intent
  - "membership" → account, subscription, login, renewal, cancellation
- For other domains:
  - gym-related → "gym"
  - hospital/medical → "healthcare"
  - school/college → "education"
  - IT/software issues → "technical"
  - Use similar logical naming for other domains

Rules:
- Choose ONLY ONE category.
- Prefer a primary category if it clearly fits.
- Otherwise, generate a concise, meaningful new category.
- Output must be a single word or short phrase (no explanation, no punctuation).

Input:
Title: {title}
Description: {description}

Output:
Return ONLY the category name.
"""

    response = await client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You are a strict classifier."},
            {"role": "user", "content": prompt}
        ],
        temperature=0
    )

    detected_type = response.choices[0].message.content.strip().lower()

    return detected_type