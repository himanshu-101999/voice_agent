from typing import Optional
from pydantic import BaseModel, EmailStr

class Token(BaseModel):
    access_token: str
    token_type: str
    user_id: int
    company_id: int | None
    role: str
    name: Optional[str] = None

class LoginRequest(BaseModel):
    email: EmailStr
    password: str