from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import List, Optional, Dict,Literal

# STEP 1 : Customer Verification
class CustomerVerifySchema(BaseModel):
    name: str
    email: EmailStr
    phone: str
    org_id: int


# STEP 2 : Customer Chat
class ChatRequestSchema(BaseModel):
    customer_id: int
    org_id: int
    question: str
    role: Literal["admin", "customer"]


# STEP 3 : Escalation Form
class EscalationFormSchema(BaseModel):
    customer_id: int
    org_id: int
    form_title: str
    form_description: Dict
    Ai_agent_solution: Optional[str] = None

class DeleteForm(BaseModel):
    form_ids:List[int]

class EndChatRequest(BaseModel):
    form_id: int
    customer_id: int
    conversation_text: str
class SaveChatHistoryRequest(BaseModel):
    customer_id: int
    user_message: str
    bot_response: str
    new_session: bool = False

class AdminCreateCustomerPayload(BaseModel):
    FirstName: str
    LastName: str
    Email: str
    Phone: Optional[str] = None
    Location : Optional[str] = None


class LeadCreateSchema(BaseModel):
    org_id: int
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=15)
    email: EmailStr
    query: str = Field(min_length=3, max_length=2000)
    title: str = Field(min_length=2, max_length=200)
    service_name: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=5, max_length=3000)
    priority: Literal["High", "Medium", "Low"]

    @field_validator("name", "query", "title", "service_name", "description", mode="before")
    @classmethod
    def trim_text_fields(cls, v):
        if isinstance(v, str):
            return v.strip()
        return v

    @field_validator("phone", mode="before")
    @classmethod
    def normalize_phone(cls, v):
        if isinstance(v, str):
            digits_only = "".join(ch for ch in v if ch.isdigit())
            if len(digits_only) < 10 or len(digits_only) > 15:
                raise ValueError("Phone must be 10 to 15 digits")
            return digits_only
        raise ValueError("Phone is required")

class DeleteLeadForm(BaseModel):
    lead_ids:List[int]


class RoleBasedChatRequestSchema(BaseModel):
    org_id: int
    question: str
    role: Literal["admin", "customer"]   
    dataset_name:List[str]
    model : Literal ["openai", "claude", "gemini"] = "openai"
    bot_id : int 
    session_id: str | None = None
