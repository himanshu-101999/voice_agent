from typing import Optional
from pydantic import BaseModel, EmailStr

class UserCreate(BaseModel):
    name: str
    email: str
    
class UpdateCustomerRequest(BaseModel):
    name : str