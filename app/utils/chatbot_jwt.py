from datetime import datetime, timedelta, timezone

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

from app.core.config import settings


CHATBOT_TOKEN_EXPIRY_DAYS = 30


def create_chatbot_verification_token(email: str, org_id: int) -> str:
    payload = {
        "email": email.strip().lower(),
        "org_id": org_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=CHATBOT_TOKEN_EXPIRY_DAYS),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_chatbot_verification_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except (ExpiredSignatureError, InvalidTokenError):
        return None
