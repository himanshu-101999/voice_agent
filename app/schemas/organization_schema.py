from pydantic import BaseModel, EmailStr
from typing import List, Optional

class OrganizationLogin(BaseModel):
    email: EmailStr
    password: str
    role: int
    

class AdminCreate(BaseModel):
    name: str
    email: EmailStr
    phone_no: int
    description: Optional[str] = None
    role_type:str

class DeleteAdmin(BaseModel):
    admin_ids: List[int]

from typing import Optional, Dict, Any

class CustomerCreate(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None

    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None

    services: Optional[Dict[str, Any]] = None
    restrictions: Optional[Dict[str, Any]] = None
    service_interruptions: Optional[Dict[str, Any]] = None
    transactions: Optional[Dict[str, Any]] = None

class DeleteCustomer(BaseModel):
    customer_ids: List[int]

class CustomerUpdateSchema(BaseModel):
    customer_id: int
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    city: Optional[str] = None

class AdminBulkUpdateItem(BaseModel):
    admin_id: int
    name: Optional[str] = None
    phone_no: Optional[int] = None
    description: Optional[str] = None


class AdminBulkUpdate(BaseModel):
    admins: List[AdminBulkUpdateItem]
