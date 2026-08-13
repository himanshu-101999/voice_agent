from pydantic import BaseModel, EmailStr
from typing import List, Optional


class SuperAdminLogin(BaseModel):
    email: EmailStr
    password: str

class OrganizationCreate(BaseModel):
    oname: str
    email: EmailStr
    phone_no: int
    location: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None

class SetPasswordRequest(BaseModel):
    token: str
    password: str
    confirm_password: str
    
class OrganizationUpdate(BaseModel):
    org_id: int
    oname: Optional[str] = None
    email: Optional[EmailStr] = None
    phone_no: Optional[int] = None
    location: Optional[str] = None
    website: Optional[str] = None
    description: Optional[str] = None
    
class BulkDeleteOrganization(BaseModel):
    org_ids: List[int]