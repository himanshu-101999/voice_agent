import re
import os
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, status
from app.core.config import settings
from jose import jwt, JWTError
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"

def hash_password(password: str) -> str:
    """
    Hash a plain password using bcrypt.
    """
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify if a plain password matches the hashed one.
    """
    return pwd_context.verify(plain_password, hashed_password)

def create_email_token(email: str):
    token = jwt.encode({"email": email}, SECRET_KEY, algorithm=ALGORITHM)
    print("GENERATED TOKEN:", token)  # DEBUG
    return token


def decode_email_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("email")
    except JWTError as e:
        print(" TOKEN ERROR:", str(e))  # DEBUG
        return None

def create_customer_token(customer_id: int):
    payload = {
        "customer_id": customer_id,
        "exp": datetime.utcnow() + timedelta(days=7)  
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_customer_token(token: str):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload.get("customer_id")
    except JWTError:
        return None

def validate_password(password: str):
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters long")

    if not re.search(r"[A-Z]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least one uppercase letter")

    if not re.search(r"[0-9]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least one number")

    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        raise HTTPException(status_code=400, detail="Password must contain at least one special character")


def create_access_token(
    *,
    user_id: int,
    email: str,
    company_id: int | None,
    role: str,
    expires_delta: timedelta | None = None
) -> str:

    payload = {
        "sub": email,
        "user_id": user_id,
        "company_id": company_id,
        "role": role

    }

    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload.update({"exp": expire})

    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


import re

def normalize_text(text: str):
    return text.strip().lower()

def normalize_phone(phone: str):
    return re.sub(r"\D", "", phone)